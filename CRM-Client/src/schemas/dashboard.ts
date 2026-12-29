import { z } from 'zod'

export const CURRENT_USER_SENTINEL = '__CURRENT_USER__'

export const DashboardObjectKeySchema = z.enum([
  'lead',
  'customer',
  'business_journey',
  'opportunity',
  'contract',
  'payment_plan',
  'payment',
  'invoice',
  'customer_activity',
])
export type DashboardObjectKey = z.infer<typeof DashboardObjectKeySchema>

export const DashboardChartTypeSchema = z.enum([
  'kpi',
  'bar',
  'line',
  'donut',
  'horizontal_bar',
  'funnel',
])
export type DashboardChartType = z.infer<typeof DashboardChartTypeSchema>

export const DashboardWidgetKindSchema = z.enum(['kpi', 'chart'])
export type DashboardWidgetKind = z.infer<typeof DashboardWidgetKindSchema>

export const DashboardAnalysisModeSchema = z.enum([
  'current_distribution',
  'conversion_funnel',
  'stage_duration',
  'stage_advancement',
  'historical_snapshot',
])
export type DashboardAnalysisMode = z.infer<typeof DashboardAnalysisModeSchema>

export const DashboardTimeGrainSchema = z.enum(['week', 'month', 'quarter', 'year'])
export type DashboardTimeGrain = z.infer<typeof DashboardTimeGrainSchema>

export const DashboardMetricOpSchema = z.enum(['count', 'sum', 'avg', 'min', 'max', 'standard'])
export type DashboardMetricOp = z.infer<typeof DashboardMetricOpSchema>

export const DashboardFilterLogicSchema = z.enum(['and', 'or'])
export type DashboardFilterLogic = z.infer<typeof DashboardFilterLogicSchema>

export const DashboardFilterOpSchema = z.enum([
  'eq',
  'neq',
  'in',
  'not_in',
  'contains',
  'gt',
  'gte',
  'lt',
  'lte',
  'between',
  'is_null',
  'is_not_null',
  'relative_period',
  'ever_entered',
])
export type DashboardFilterOp = z.infer<typeof DashboardFilterOpSchema>

export const DashboardTeamAccessLevelSchema = z.enum(['none', 'view', 'edit'])
export type DashboardTeamAccessLevel = z.infer<typeof DashboardTeamAccessLevelSchema>

export const DashboardShareAccessLevelSchema = z.enum(['none', 'view', 'edit', 'manage'])
export type DashboardShareAccessLevel = z.infer<typeof DashboardShareAccessLevelSchema>

export const DashboardEffectiveAccessSchema = z.enum(['view', 'edit', 'manage'])
export type DashboardEffectiveAccess = z.infer<typeof DashboardEffectiveAccessSchema>

export const ChartTemplateScopeSchema = z.enum(['personal', 'team'])
export type ChartTemplateScope = z.infer<typeof ChartTemplateScopeSchema>

export const DashboardValueFormatSchema = z.enum(['money', 'number', 'decimal', 'ratio'])
export type DashboardValueFormat = z.infer<typeof DashboardValueFormatSchema>

export const DashboardKpiVizStyleSchema = z.enum(['none', 'sparkline', 'progress', 'ring'])
export type DashboardKpiVizStyle = z.infer<typeof DashboardKpiVizStyleSchema>

export const DashboardDwellAggSchema = z.enum(['avg', 'max', 'min'])
export type DashboardDwellAgg = z.infer<typeof DashboardDwellAggSchema>

export const DashboardSnapshotSplitModeSchema = z.enum(['none', 'historical_status', 'current_status'])
export type DashboardSnapshotSplitMode = z.infer<typeof DashboardSnapshotSplitModeSchema>

export const DashboardToneSchema = z.enum(['neutral', 'brand', 'success', 'warning', 'danger'])
export type DashboardTone = z.infer<typeof DashboardToneSchema>

const FilterScalarSchema = z.union([z.string(), z.number(), z.boolean()])

export const DashboardFilterConditionSchema = z.object({
  field: z.string().min(1),
  operator: DashboardFilterOpSchema,
  value: z.union([FilterScalarSchema, z.array(z.union([z.string(), z.number()])), z.null()]).optional().default(null),
})
export type DashboardFilterCondition = z.infer<typeof DashboardFilterConditionSchema>

export const DashboardFilterGroupSchema = z.object({
  logic: DashboardFilterLogicSchema.default('and'),
  conditions: z.array(DashboardFilterConditionSchema).default([]),
})
export type DashboardFilterGroup = z.infer<typeof DashboardFilterGroupSchema>

export const DashboardGlobalFiltersSchema = z.object({
  date_preset: z.string().nullable().optional().default(null),
  start_date: z.string().nullable().optional().default(null),
  end_date: z.string().nullable().optional().default(null),
  owner_ids: z.array(z.string()).default([]),
  product_ids: z.array(z.string()).default([]),
})
export type DashboardGlobalFilters = z.infer<typeof DashboardGlobalFiltersSchema>

export const DashboardWidgetConfigSchema = z.object({
  object_key: DashboardObjectKeySchema,
  analysis_mode: DashboardAnalysisModeSchema.default('current_distribution'),
  metric_op: DashboardMetricOpSchema.default('count'),
  metric_field: z.string().nullable().optional().default(null),
  standard_metric: z.string().nullable().optional().default(null),
  base_rule: z.string().nullable().optional().default(null),
  primary_dimension: z.string().nullable().optional().default(null),
  time_grain: DashboardTimeGrainSchema.nullable().optional().default(null),
  secondary_dimension: z.string().nullable().optional().default(null),
  chart_type: DashboardChartTypeSchema.default('bar'),
  filters: DashboardFilterGroupSchema.default({ logic: 'and', conditions: [] }),
  stacked: z.boolean().default(false),
  compare_previous: z.boolean().default(false),
  target_value: z.number().nullable().optional().default(null),
  target_label: z.string().nullable().optional().default(null),
  kpi_viz: DashboardKpiVizStyleSchema.default('none'),
  subtitle: z.string().nullable().optional().default(null),
  stage_field: z.string().nullable().optional().default(null),
  stage_keys: z.array(z.string()).optional().default([]),
  funnel_terminal_stage: z.string().nullable().optional().default(null),
  dwell_agg: DashboardDwellAggSchema.optional().default('avg'),
  dwell_only_active: z.boolean().optional().default(false),
  snapshot_split_mode: DashboardSnapshotSplitModeSchema.optional().default('none'),
})
export type DashboardWidgetConfig = z.infer<typeof DashboardWidgetConfigSchema>

export const DashboardOptionItemSchema = z.object({
  value: z.string(),
  label: z.string(),
})
export type DashboardOptionItem = z.infer<typeof DashboardOptionItemSchema>

export const DashboardFieldMetaSchema = z.object({
  key: z.string(),
  label: z.string(),
  kind: z.string(),
  aggregable: z.boolean().default(false),
  groupable: z.boolean().default(false),
  temporal: z.boolean().default(false),
  filterable: z.boolean().default(true),
  supports_current_user: z.boolean().default(false),
  filter_ops: z.array(z.string()).default([]),
  options: z.array(DashboardOptionItemSchema).default([]),
})
export type DashboardFieldMeta = z.infer<typeof DashboardFieldMetaSchema>

export const DashboardStandardMetricMetaSchema = z.object({
  key: z.string(),
  label: z.string(),
  definition: z.string(),
  value_format: DashboardValueFormatSchema,
  default_rule: z.string().nullable().optional().default(null),
})
export type DashboardStandardMetricMeta = z.infer<typeof DashboardStandardMetricMetaSchema>

export const DashboardStageMetaSchema = z.object({
  key: z.string(),
  label: z.string(),
  is_terminal: z.boolean().default(false),
  terminal_polarity: z.enum(['positive', 'negative']).nullable().optional().default(null),
})
export type DashboardStageMeta = z.infer<typeof DashboardStageMetaSchema>

export const DashboardStageTrackMetaSchema = z.object({
  key: z.string(),
  label: z.string(),
  stages: z.array(DashboardStageMetaSchema).default([]),
  terminals: z.array(DashboardStageMetaSchema).default([]),
  default_stage_keys: z.array(z.string()).default([]),
  default_terminal_key: z.string().nullable().optional().default(null),
})
export type DashboardStageTrackMeta = z.infer<typeof DashboardStageTrackMetaSchema>

export const DashboardObjectMetaSchema = z.object({
  key: DashboardObjectKeySchema,
  label: z.string(),
  business_date: z.string(),
  can_view: z.boolean(),
  scope: z.enum(['none', 'own', 'all']),
  supports_product_split: z.boolean(),
  supports_product_filter: z.boolean(),
  fields: z.array(DashboardFieldMetaSchema),
  dimensions: z.array(DashboardFieldMetaSchema),
  standard_metrics: z.array(DashboardStandardMetricMetaSchema),
  supported_analysis_modes: z.array(DashboardAnalysisModeSchema).default(['current_distribution']),
  stage_tracks: z.array(DashboardStageTrackMetaSchema).default([]),
  supports_historical_snapshot: z.boolean().default(false),
  snapshot_start_date: z.string().nullable().optional().default(null),
})
export type DashboardObjectMeta = z.infer<typeof DashboardObjectMetaSchema>

export const DashboardMemberOptionSchema = z.object({
  id: z.string(),
  name: z.string(),
  email: z.string().nullable().optional().default(null),
  role_names: z.array(z.string()).default([]),
  is_me: z.boolean().default(false),
})
export type DashboardMemberOption = z.infer<typeof DashboardMemberOptionSchema>

export const DashboardMetadataResponseSchema = z.object({
  can_manage_team_dashboards: z.boolean(),
  team_name: z.string(),
  objects: z.array(DashboardObjectMetaSchema),
  members: z.array(DashboardMemberOptionSchema),
  products: z.array(DashboardOptionItemSchema),
  date_presets: z.array(DashboardOptionItemSchema),
})
export type DashboardMetadataResponse = z.infer<typeof DashboardMetadataResponseSchema>

export const DashboardWidgetResponseSchema = z.object({
  public_id: z.string(),
  title: z.string(),
  widget_kind: DashboardWidgetKindSchema,
  chart_type: DashboardChartTypeSchema,
  config: DashboardWidgetConfigSchema,
  row_index: z.number(),
  col_order: z.number(),
  col_span: z.number(),
  height_px: z.number().nullable().optional().default(null),
  source_template_key: z.string().nullable().optional().default(null),
  created_time: z.string(),
  updated_time: z.string(),
})
export type DashboardWidgetResponse = z.infer<typeof DashboardWidgetResponseSchema>

export const DashboardSummaryResponseSchema = z.object({
  public_id: z.string(),
  name: z.string(),
  description: z.string().nullable().optional().default(null),
  is_system_preset: z.boolean(),
  preset_key: z.string().nullable().optional().default(null),
  team_access: DashboardTeamAccessLevelSchema,
  owner_id: z.number(),
  owner_name: z.string(),
  is_owner: z.boolean(),
  effective_access: DashboardEffectiveAccessSchema,
  is_pinned: z.boolean(),
  pin_order: z.number().nullable().optional().default(null),
  widget_count: z.number(),
  share_summary: z.string(),
  preview_chart_types: z.array(DashboardChartTypeSchema).default([]),
  default_filters: DashboardGlobalFiltersSchema.default({
    date_preset: null,
    start_date: null,
    end_date: null,
    owner_ids: [],
    product_ids: [],
  }),
  version: z.number(),
  created_time: z.string(),
  updated_time: z.string(),
})
export type DashboardSummaryResponse = z.infer<typeof DashboardSummaryResponseSchema>

export const DashboardDetailResponseSchema = DashboardSummaryResponseSchema.extend({
  widgets: z.array(DashboardWidgetResponseSchema).default([]),
})
export type DashboardDetailResponse = z.infer<typeof DashboardDetailResponseSchema>

export const DashboardListResponseSchema = z.object({
  pinned: z.array(DashboardSummaryResponseSchema),
  items: z.array(DashboardSummaryResponseSchema),
  can_manage_team_dashboards: z.boolean(),
})
export type DashboardListResponse = z.infer<typeof DashboardListResponseSchema>

export const DashboardPinOrderResponseSchema = z.object({
  dashboard_ids: z.array(z.string()),
})
export type DashboardPinOrderResponse = z.infer<typeof DashboardPinOrderResponseSchema>

export const DashboardShareMemberItemSchema = z.object({
  user_id: z.number(),
  name: z.string(),
  email: z.string().nullable().optional().default(null),
  role_names: z.array(z.string()).default([]),
  access_level: z.enum(['view', 'edit', 'manage']),
  is_owner: z.boolean().default(false),
})
export type DashboardShareMemberItem = z.infer<typeof DashboardShareMemberItemSchema>

export const DashboardSharesResponseSchema = z.object({
  dashboard_id: z.string(),
  dashboard_name: z.string(),
  is_system_preset: z.boolean(),
  can_manage_shares: z.boolean(),
  can_manage_team_access: z.boolean(),
  team_name: z.string(),
  team_access: DashboardTeamAccessLevelSchema,
  members: z.array(DashboardShareMemberItemSchema),
})
export type DashboardSharesResponse = z.infer<typeof DashboardSharesResponseSchema>

export const ChartTemplateItemResponseSchema = z.object({
  public_id: z.string(),
  key: z.string(),
  name: z.string(),
  description: z.string(),
  category: z.string(),
  scope: z.enum(['system', 'team', 'personal']),
  chart_type: DashboardChartTypeSchema,
  widget_kind: DashboardWidgetKindSchema,
  config: DashboardWidgetConfigSchema,
  owner_name: z.string().nullable().optional().default(null),
  can_delete: z.boolean().default(false),
})
export type ChartTemplateItemResponse = z.infer<typeof ChartTemplateItemResponseSchema>

export const ChartTemplateCategoryCountSchema = z.object({
  key: z.string(),
  label: z.string(),
  count: z.number(),
})
export type ChartTemplateCategoryCount = z.infer<typeof ChartTemplateCategoryCountSchema>

export const ChartTemplateListResponseSchema = z.object({
  categories: z.array(ChartTemplateCategoryCountSchema),
  items: z.array(ChartTemplateItemResponseSchema),
  can_share_team_template: z.boolean(),
})
export type ChartTemplateListResponse = z.infer<typeof ChartTemplateListResponseSchema>

export const DashboardSeriesPointSchema = z.object({
  bucket_key: z.string(),
  bucket_label: z.string(),
  value: z.number().nullable().optional().default(null),
  display: z.string(),
  previous_value: z.number().nullable().optional().default(null),
  previous_display: z.string().nullable().optional().default(null),
  target_rate: z.number().nullable().optional().default(null),
  is_pre_snapshot: z.boolean().optional().default(false),
  is_current_period: z.boolean().optional().default(false),
})
export type DashboardSeriesPoint = z.infer<typeof DashboardSeriesPointSchema>

export const DashboardSeriesSchema = z.object({
  key: z.string(),
  label: z.string(),
  points: z.array(DashboardSeriesPointSchema),
})
export type DashboardSeries = z.infer<typeof DashboardSeriesSchema>

export const DashboardSummaryTableColumnSchema = z.object({
  key: z.string(),
  label: z.string(),
  align: z.enum(['left', 'right']).default('right'),
  kind: z.enum(['dimension', 'series', 'total', 'target_rate']).default('series'),
})
export type DashboardSummaryTableColumn = z.infer<typeof DashboardSummaryTableColumnSchema>

export const DashboardSummaryTableRowSchema = z.object({
  bucket_key: z.string(),
  bucket_label: z.string(),
  cells: z.record(z.string(), z.string()),
  numeric_cells: z.record(z.string(), z.number().nullable()).default({}),
  target_rate: z.number().nullable().optional().default(null),
  target_met: z.boolean().nullable().optional().default(null),
})
export type DashboardSummaryTableRow = z.infer<typeof DashboardSummaryTableRowSchema>

export const DashboardKpiSummarySchema = z.object({
  value: z.number().nullable().optional().default(null),
  display: z.string(),
  previous_value: z.number().nullable().optional().default(null),
  previous_display: z.string().nullable().optional().default(null),
  delta_rate: z.number().nullable().optional().default(null),
  delta_display: z.string().nullable().optional().default(null),
  delta_positive: z.boolean().nullable().optional().default(null),
  target_value: z.number().nullable().optional().default(null),
  target_display: z.string().nullable().optional().default(null),
  target_rate: z.number().nullable().optional().default(null),
  secondary_left: z.string().nullable().optional().default(null),
  secondary_right: z.string().nullable().optional().default(null),
  sparkline: z.array(z.number()).default([]),
})
export type DashboardKpiSummary = z.infer<typeof DashboardKpiSummarySchema>

export const DashboardFunnelStepSchema = z.object({
  key: z.string(),
  label: z.string(),
  count: z.number(),
  display: z.string(),
  step_rate: z.number(),
  overall_rate: z.number(),
  dropoff_count: z.number(),
  is_terminal: z.boolean().default(false),
  terminal_polarity: z.enum(['positive', 'negative']).nullable().optional().default(null),
})
export type DashboardFunnelStep = z.infer<typeof DashboardFunnelStepSchema>

export const DashboardHeaderBadgeSchema = z.object({
  label: z.string(),
  tone: DashboardToneSchema.default('neutral'),
  dot: z.boolean().default(false),
})
export type DashboardHeaderBadge = z.infer<typeof DashboardHeaderBadgeSchema>

export const DashboardQueryResponseSchema = z.object({
  status: z.enum(['ok', 'empty', 'filtered_empty', 'permission_denied', 'error']),
  object_key: DashboardObjectKeySchema,
  object_label: z.string(),
  chart_type: DashboardChartTypeSchema,
  analysis_mode: DashboardAnalysisModeSchema.optional().default('current_distribution'),
  value_format: DashboardValueFormatSchema,
  metric_label: z.string(),
  primary_dimension_label: z.string().nullable().optional().default(null),
  secondary_dimension_label: z.string().nullable().optional().default(null),
  time_grain: DashboardTimeGrainSchema.nullable().optional().default(null),
  kpi: DashboardKpiSummarySchema.nullable().optional().default(null),
  series: z.array(DashboardSeriesSchema).default([]),
  bucket_keys: z.array(z.string()).default([]),
  bucket_labels: z.array(z.string()).default([]),
  summary_columns: z.array(DashboardSummaryTableColumnSchema).default([]),
  summary_rows: z.array(DashboardSummaryTableRowSchema).default([]),
  target_value: z.number().nullable().optional().default(null),
  target_display: z.string().nullable().optional().default(null),
  scope_label: z.string().nullable().optional().default(null),
  scope_clipped: z.boolean().default(false),
  scope_clip_reason: z.string().nullable().optional().default(null),
  permission_message: z.string().nullable().optional().default(null),
  deprecated_notice: z.string().nullable().optional().default(null),
  deprecation_notice: z.string().nullable().optional().default(null),
  product_filter_note: z.string().nullable().optional().default(null),
  total_records: z.number().default(0),
  fingerprint: z.string().nullable().optional().default(null),
  funnel_steps: z.array(DashboardFunnelStepSchema).optional().default([]),
  header_badge: DashboardHeaderBadgeSchema.nullable().optional().default(null),
  bucket_tones: z.array(DashboardToneSchema).optional().default([]),
  snapshot_start_date: z.string().nullable().optional().default(null),
  pre_snapshot_count: z.number().optional().default(0),
  current_bucket_index: z.number().nullable().optional().default(null),
})
export type DashboardQueryResponse = z.infer<typeof DashboardQueryResponseSchema>

export const DashboardAIGenerateStatusSchema = z.enum([
  'ok',
  'ambiguous',
  'unsupported',
  'permission_denied',
  'error',
])
export type DashboardAIGenerateStatus = z.infer<typeof DashboardAIGenerateStatusSchema>

export const DashboardAIGenerateResponseSchema = z.object({
  status: DashboardAIGenerateStatusSchema,
  title: z.string().nullable().optional().default(null),
  config: DashboardWidgetConfigSchema.nullable().optional().default(null),
  preview: DashboardQueryResponseSchema.nullable().optional().default(null),
  reason: z.string().nullable().optional().default(null),
  suggestions: z.array(z.string()).optional().default([]),
})
export type DashboardAIGenerateResponse = z.infer<typeof DashboardAIGenerateResponseSchema>

export const DashboardRefreshCheckResponseSchema = z.object({
  has_updates: z.boolean(),
  changed_widget_ids: z.array(z.string()).default([]),
})
export type DashboardRefreshCheckResponse = z.infer<typeof DashboardRefreshCheckResponseSchema>

export const DashboardDrilldownKpiCellSchema = z.object({
  key: z.string(),
  label: z.string(),
  value: z.string(),
  sub: z.string().nullable().optional().default(null),
  tone: z.enum(['default', 'brand', 'success', 'warning', 'danger']).default('default'),
})
export type DashboardDrilldownKpiCell = z.infer<typeof DashboardDrilldownKpiCellSchema>

export const DashboardDrilldownColumnSchema = z.object({
  key: z.string(),
  label: z.string(),
  width: z.string().default('minmax(0, 1fr)'),
  align: z.enum(['left', 'right']).default('left'),
})
export type DashboardDrilldownColumn = z.infer<typeof DashboardDrilldownColumnSchema>

export const DashboardDrilldownRowSchema = z.object({
  row_id: z.string(),
  entity_type: DashboardObjectKeySchema,
  entity_id: z.string(),
  customer_id: z.string().nullable().optional().default(null),
  title: z.string(),
  subtitle: z.string().nullable().optional().default(null),
  cells: z.record(z.string(), z.string()).default({}),
  status_domain: z.string().nullable().optional().default(null),
  status_value: z.string().nullable().optional().default(null),
  cell_tones: z.record(z.string(), DashboardToneSchema).optional().default({}),
})
export type DashboardDrilldownRow = z.infer<typeof DashboardDrilldownRowSchema>

export const DashboardDrilldownResponseSchema = z.object({
  title: z.string(),
  badge: z.string().nullable().optional().default(null),
  header_badge: DashboardHeaderBadgeSchema.nullable().optional().default(null),
  object_key: DashboardObjectKeySchema,
  object_label: z.string(),
  total: z.number(),
  skip: z.number(),
  limit: z.number(),
  sort_label: z.string(),
  summary_cells: z.array(DashboardDrilldownKpiCellSchema),
  columns: z.array(DashboardDrilldownColumnSchema),
  items: z.array(DashboardDrilldownRowSchema),
  scope_clipped: z.boolean().default(false),
  scope_clip_reason: z.string().nullable().optional().default(null),
})
export type DashboardDrilldownResponse = z.infer<typeof DashboardDrilldownResponseSchema>

export const VoidResponseSchema = z.unknown()

export interface ChartDrilldownPayload {
  bucketKey: string | null
  bucketLabel: string | null
  seriesKey: string | null
  seriesLabel: string | null
}
