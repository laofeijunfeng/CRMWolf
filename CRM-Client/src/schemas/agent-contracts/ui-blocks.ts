import { z } from 'zod'

import { CRMResourceSchema, EntityRefSchema } from './common'
import {
  AgentErrorCodeSchema,
  AgentUIActionSchema,
  AgentUIValueSchema
} from './ui-actions'
import { InteractionBlockObjectSchema, validateInteractionBlock } from './ui-interactions'
import { containsRawHtml, restrictedMarkdownError } from './markdown'
import { DashboardWidgetConfigSchema } from '@/schemas/dashboard'

export const EntityFieldSchema = z.object({
  key: z.string().min(1).max(128),
  label: z.string().min(1).max(200),
  value: AgentUIValueSchema
}).strict()

export const EntityListItemSchema = z.object({
  entity_ref: EntityRefSchema
}).strict()

export const InlineEntityMentionSchema = z.object({
  quote: z.string().min(1).max(200),
  entity_ref: EntityRefSchema
}).strict()

const TextBlockObjectSchema = z.object({
  id: z.string().min(1).max(128),
  type: z.literal('text'),
  format: z.enum(['plain', 'markdown']),
  text: z.string().max(10000),
  entity_mentions: z.array(InlineEntityMentionSchema).max(20).nullable().optional()
}).strict()

const EntityListBlockObjectSchema = z.object({
  id: z.string().min(1).max(128),
  type: z.literal('entity_list'),
  entity_type: CRMResourceSchema,
  items: z.array(EntityListItemSchema).max(100).default([]),
  total: z.number().int().nonnegative(),
  result_set_id: z.string().min(1).max(128).nullable().optional()
}).strict()

export const EntityCardSectionSchema = z.object({
  key: z.string().min(1).max(128),
  title: z.string().max(200).nullable().optional(),
  fields: z.array(EntityFieldSchema).max(12).default([])
}).strict()

const EntityCardBlockObjectSchema = z.object({
  id: z.string().min(1).max(128),
  type: z.literal('entity_card'),
  entity_type: CRMResourceSchema,
  ref_id: z.string().min(1).max(128),
  title: z.string().min(1).max(200),
  sections: z.array(EntityCardSectionSchema).max(8).default([]),
  actions: z.array(AgentUIActionSchema).max(5).default([])
}).strict()

export const TableColumnSchema = z.object({
  key: z.string().min(1).max(128),
  label: z.string().min(1).max(200),
  align: z.enum(['left', 'center', 'right']).default('left')
}).strict()

const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/

function parseIsoDate(value: string): Date | null {
  if (!ISO_DATE_RE.test(value)) return null
  const [year, month, day] = value.split('-').map(Number)
  if (year === undefined || month === undefined || day === undefined) return null
  const parsed = new Date(Date.UTC(year, month - 1, day))
  if (
    parsed.getUTCFullYear() !== year
    || parsed.getUTCMonth() !== month - 1
    || parsed.getUTCDate() !== day
  ) {
    return null
  }
  return parsed
}

export const UIAnalyticsTimeWindowSchema = z.object({
  start: z.string().length(10),
  end: z.string().length(10),
  grain: z.enum(['day', 'week', 'month', 'quarter', 'year']),
  label: z.string().min(1).max(50)
}).strict().superRefine((window, context) => {
  const start = parseIsoDate(window.start)
  const end = parseIsoDate(window.end)
  if (start === null) {
    context.addIssue({ code: z.ZodIssueCode.custom, message: 'time_window.start must be YYYY-MM-DD', path: ['start'] })
  }
  if (end === null) {
    context.addIssue({ code: z.ZodIssueCode.custom, message: 'time_window.end must be YYYY-MM-DD', path: ['end'] })
  }
  if (start !== null && end !== null) {
    const diffDays = (end.getTime() - start.getTime()) / 86_400_000
    if (diffDays < 0) {
      context.addIssue({ code: z.ZodIssueCode.custom, message: 'time_window.end must be >= time_window.start', path: ['end'] })
    } else if (diffDays > 730) {
      context.addIssue({ code: z.ZodIssueCode.custom, message: 'time_window span exceeds 730 days', path: ['end'] })
    }
  }
})

export const UIVerifyRouteSchema = z.object({
  name: z.string().min(1).max(128),
  query: z.record(z.string().min(1).max(64), z.string().max(500)).default({})
}).strict().superRefine((route, context) => {
  if (Object.keys(route.query).length > 20) {
    context.addIssue({ code: z.ZodIssueCode.custom, message: 'verify_route.query cannot exceed 20 keys', path: ['query'] })
  }
})

export const UIProvenanceMetadataSchema = z.object({
  metric_definition: z.string().min(1).max(500),
  time_window: UIAnalyticsTimeWindowSchema,
  scope_label: z.string().min(1).max(200),
  scope_clipped: z.boolean(),
  scope_clip_reason: z.string().min(1).max(500).nullable().optional(),
  verify_route: UIVerifyRouteSchema
}).strict().superRefine((prov, context) => {
  const hasReason = prov.scope_clip_reason != null
  if (prov.scope_clipped !== hasReason) {
    context.addIssue({ code: z.ZodIssueCode.custom, message: 'scope_clip_reason is required exactly when scope_clipped is true', path: ['scope_clip_reason'] })
  }
})

export const ChartSeriesSchema = z.object({
  key: z.string().min(1).max(128),
  label: z.string().min(1).max(200),
  role: z.enum(['primary', 'comparison']),
  comparison_kind: z.enum(['previous_period', 'year_over_year', 'segment']).nullable().optional(),
  values: z.array(AgentUIValueSchema).min(1).max(100)
}).strict().superRefine((series, context) => {
  const hasKind = series.comparison_kind != null
  if ((series.role === 'comparison') !== hasKind) {
    context.addIssue({ code: z.ZodIssueCode.custom, message: 'comparison_kind is required exactly for comparison series', path: ['comparison_kind'] })
  }
})

export const ChartCategorySchema = z.object({
  key: z.string().min(1).max(128),
  label: z.string().min(1).max(200),
  drilldown_action_id: z.string().min(1).max(128).nullable().optional()
}).strict()

export const ChartPointSchema = z.object({
  key: z.string().length(10),
  label: z.string().min(1).max(50)
}).strict().superRefine((point, context) => {
  if (parseIsoDate(point.key) === null) {
    context.addIssue({ code: z.ZodIssueCode.custom, message: 'points[].key must be YYYY-MM-DD', path: ['key'] })
  }
})

export const DrilldownTemplateSchema = z.object({
  label: z.string().min(1).max(200),
  dimension: z.string().min(1).max(128)
}).strict()

export const ChartToneSchema = z.enum(['neutral', 'brand', 'success', 'warning', 'danger'])

export const ChartHeaderBadgeSchema = z.object({
  label: z.string().min(1).max(64),
  tone: ChartToneSchema.default('neutral'),
  dot: z.boolean().default(false)
}).strict()

export const ChartFunnelStepSchema = z.object({
  key: z.string().min(1).max(128),
  label: z.string().min(1).max(200),
  count: z.number().int().nonnegative(),
  display: z.string().min(1).max(64),
  step_rate: z.number().min(0).max(100),
  overall_rate: z.number().min(0).max(100),
  dropoff_count: z.number().int().nonnegative(),
  is_terminal: z.boolean().default(false),
  terminal_polarity: z.enum(['positive', 'negative']).nullable().optional()
}).strict()

export const ChartSnapshotMetaSchema = z.object({
  snapshot_start_date: z.string().length(10).nullable().optional(),
  pre_snapshot_count: z.number().int().nonnegative().default(0),
  current_bucket_index: z.number().int().nonnegative().nullable().optional()
}).strict().superRefine((meta, context) => {
  if (meta.snapshot_start_date != null && parseIsoDate(meta.snapshot_start_date) === null) {
    context.addIssue({
      code: z.ZodIssueCode.custom,
      message: 'snapshot_meta.snapshot_start_date must be YYYY-MM-DD',
      path: ['snapshot_start_date']
    })
  }
})

export const ChartDashboardSaveSpecSchema = z.object({
  saveable: z.boolean(),
  default_title: z.string().min(1).max(120),
  config: DashboardWidgetConfigSchema.nullable().optional(),
  disabled_reason: z.string().min(1).max(200).nullable().optional()
}).strict().superRefine((spec, context) => {
  if (spec.saveable && spec.config == null) {
    context.addIssue({
      code: z.ZodIssueCode.custom,
      message: 'saveable dashboard_save requires config',
      path: ['config']
    })
  }
  if (spec.saveable && spec.disabled_reason != null) {
    context.addIssue({
      code: z.ZodIssueCode.custom,
      message: 'saveable dashboard_save must not set disabled_reason',
      path: ['disabled_reason']
    })
  }
  if (!spec.saveable && spec.disabled_reason == null) {
    context.addIssue({
      code: z.ZodIssueCode.custom,
      message: 'unsaveable dashboard_save requires disabled_reason',
      path: ['disabled_reason']
    })
  }
})

const ChartBlockObjectSchema = z.object({
  id: z.string().min(1).max(128),
  type: z.literal('chart'),
  chart_type: z.enum(['bar', 'line', 'donut', 'funnel', 'horizontal_bar']),
  title: z.string().min(1).max(200),
  unit: z.string().min(1).max(20).nullable().optional(),
  series: z.array(ChartSeriesSchema).min(1).max(8),
  categories: z.array(ChartCategorySchema).nullable().optional(),
  points: z.array(ChartPointSchema).nullable().optional(),
  drilldown_action_template: DrilldownTemplateSchema.nullable().optional(),
  stacked: z.boolean().optional(),
  target_value: z.number().nonnegative().nullable().optional(),
  target_display: z.string().min(1).max(64).nullable().optional(),
  target_label: z.string().min(1).max(40).nullable().optional(),
  header_badge: ChartHeaderBadgeSchema.nullable().optional(),
  bucket_tones: z.array(ChartToneSchema).min(1).max(50).nullable().optional(),
  funnel_steps: z.array(ChartFunnelStepSchema).min(1).max(8).nullable().optional(),
  snapshot_meta: ChartSnapshotMetaSchema.nullable().optional(),
  dashboard_save: ChartDashboardSaveSpecSchema.nullable().optional(),
  provenance: UIProvenanceMetadataSchema
}).strict()

export const AnalysisContextItemSchema = z.object({
  key: z.string().min(1).max(128),
  target: z.enum(['filter', 'dimension', 'time_window', 'metric']),
  label: z.string().min(1).max(50),
  display: z.string().min(1).max(200),
  origin: z.enum(['inherited', 'current'])
}).strict()

const AnalysisContextBlockObjectSchema = z.object({
  id: z.string().min(1).max(128),
  type: z.literal('analysis_context'),
  context_id: z.string().min(1).max(128),
  subject: z.string().min(1).max(200),
  items: z.array(AnalysisContextItemSchema).min(1).max(12)
}).strict()

export const TableCellSchema = z.object({
  column_key: z.string().min(1).max(128),
  value: AgentUIValueSchema,
  entity_ref: EntityRefSchema.nullable().optional()
}).strict()

export const TableRowSchema = z.object({
  id: z.string().min(1).max(128),
  cells: z.array(TableCellSchema).max(20).default([])
}).strict().superRefine((row, context) => {
  const keys = row.cells.map(cell => cell.column_key)
  if (new Set(keys).size !== keys.length) {
    context.addIssue({ code: z.ZodIssueCode.custom, message: 'table row column_key values must be unique', path: ['cells'] })
  }
})

const TableBlockObjectSchema = z.object({
  id: z.string().min(1).max(128),
  type: z.literal('table'),
  columns: z.array(TableColumnSchema).min(1).max(20),
  rows: z.array(TableRowSchema).max(100).default([]),
  caption: z.string().max(200).nullable().optional(),
  provenance: UIProvenanceMetadataSchema.nullable().optional()
}).strict()

export const TimelineItemSchema = z.object({
  id: z.string().min(1).max(128),
  occurred_at: z.string().min(1).max(64),
  title: z.string().min(1).max(200),
  description: z.string().max(10000).nullable().optional(),
  actor: z.string().max(200).nullable().optional(),
  status: z.string().max(128).nullable().optional()
}).strict()

const TimelineBlockObjectSchema = z.object({
  id: z.string().min(1).max(128),
  type: z.literal('timeline'),
  items: z.array(TimelineItemSchema).max(100).default([])
}).strict()

/** One executed call under a process step; counts and server-authored words only, never result rows or argument summaries. */
export const ProcessItemCallSchema = z.object({
  tool: z.string().min(1).max(64),
  source: z.string().max(120).optional(),
  conditions: z.array(z.string().min(1).max(120)).max(8).optional(),
  status: z.enum(['RUNNING', 'COMPLETED', 'FAILED', 'REJECTED', 'CANCELLED']),
  elapsed_ms: z.number().int().nonnegative().nullable().optional(),
  hits: z.number().int().nonnegative().nullable().optional(),
  empty: z.boolean().optional(),
  truncated: z.boolean().optional(),
  scope_clipped: z.boolean().optional(),
  scope_clip_reason: z.string().max(200).nullable().optional(),
  retried: z.boolean().optional(),
  error_code: z.string().max(64).nullable().optional(),
  error_message: z.string().max(300).nullable().optional()
}).strict()

export const ProcessItemSchema = z.object({
  key: z.string().min(1).max(128).regex(/^[a-z][a-z0-9_]*$/),
  title: z.string().min(1).max(200),
  status: z.enum(['PENDING', 'RUNNING', 'COMPLETED', 'WAITING', 'FAILED', 'CANCELLED', 'SKIPPED']),
  description: z.string().max(2000).nullable().optional(),
  elapsed_ms: z.number().int().nonnegative().nullable().optional(),
  /** Legacy flag from before `calls` existed; it always meant "the result was truncated". */
  clipped: z.boolean().optional(),
  calls: z.array(ProcessItemCallSchema).max(4).optional(),
  model_ms: z.number().int().nonnegative().nullable().optional(),
  rejected: z.boolean().optional()
}).strict()

const ProcessBlockObjectSchema = z.object({
  id: z.string().min(1).max(128),
  type: z.literal('process'),
  title: z.string().min(1).max(200),
  items: z.array(ProcessItemSchema).min(1).max(20),
  summary: z.string().max(200).nullable().optional(),
  elapsed_ms: z.number().int().nonnegative().nullable().optional()
}).strict()

export const AgentUIMetricSchema = z.object({
  key: z.string().min(1).max(128),
  label: z.string().min(1).max(200),
  value: AgentUIValueSchema,
  change: AgentUIValueSchema.nullable().optional()
}).strict()

const MetricGroupBlockObjectSchema = z.object({
  id: z.string().min(1).max(128),
  type: z.literal('metric_group'),
  metrics: z.array(AgentUIMetricSchema).min(1).max(12),
  provenance: UIProvenanceMetadataSchema.nullable().optional()
}).strict()

const NoticeBlockObjectSchema = z.object({
  id: z.string().min(1).max(128),
  type: z.literal('notice'),
  tone: z.enum(['info', 'success', 'warning']),
  code: z.literal('PROPOSAL_UNAVAILABLE').nullable().optional(),
  title: z.string().max(200).nullable().optional(),
  text: z.string().min(1).max(10000),
  /** 服务端签发的只读改问/去路入口；只是次要动作，不是主交互。 */
  actions: z.array(AgentUIActionSchema).max(3).optional()
}).strict()

const ErrorBlockObjectSchema = z.object({
  id: z.string().min(1).max(128),
  type: z.literal('error'),
  code: AgentErrorCodeSchema,
  title: z.string().min(1).max(200),
  message: z.string().min(1).max(10000),
  retryable: z.boolean(),
  trace_id: z.string().min(1).max(128).nullable().optional(),
  actions: z.array(AgentUIActionSchema).max(3).optional()
}).strict()

const ActionResultBlockObjectSchema = z.object({
  id: z.string().min(1).max(128),
  type: z.literal('action_result'),
  action_id: z.string().min(1).max(128),
  status: z.enum(['SUCCESS', 'FAILED', 'CANCELLED']),
  title: z.string().min(1).max(200),
  message: z.string().min(1).max(10000),
  entity_ref: EntityRefSchema.nullable().optional(),
  subject: EntityRefSchema.nullable().optional(),
  hint: z.string().min(1).max(400).nullable().optional()
}).strict()

const PaginationBlockObjectSchema = z.object({
  id: z.string().min(1).max(128),
  type: z.literal('pagination'),
  result_set_id: z.string().min(1).max(128),
  range_start: z.number().int().min(1),
  range_end: z.number().int().min(1),
  total: z.number().int().nonnegative().nullable().optional(),
  previous_action_id: z.string().min(1).max(128).nullable().optional(),
  next_action_id: z.string().min(1).max(128).nullable().optional()
}).strict()

const CompositePartSchema = z.discriminatedUnion('type', [
  TextBlockObjectSchema,
  EntityListBlockObjectSchema,
  EntityCardBlockObjectSchema,
  TableBlockObjectSchema,
  TimelineBlockObjectSchema,
  MetricGroupBlockObjectSchema,
  ChartBlockObjectSchema,
  NoticeBlockObjectSchema,
  ErrorBlockObjectSchema,
  ActionResultBlockObjectSchema,
  PaginationBlockObjectSchema
])

/** One display slot holding several read-only parts; never interaction, process or another composite. */
const CompositeBlockObjectSchema = z.object({
  id: z.string().min(1).max(128),
  type: z.literal('composite'),
  blocks: z.array(CompositePartSchema).min(2).max(28)
}).strict()

const RawAgentUIBlockSchema = z.discriminatedUnion('type', [
  TextBlockObjectSchema,
  EntityListBlockObjectSchema,
  EntityCardBlockObjectSchema,
  TableBlockObjectSchema,
  TimelineBlockObjectSchema,
  ProcessBlockObjectSchema,
  MetricGroupBlockObjectSchema,
  ChartBlockObjectSchema,
  AnalysisContextBlockObjectSchema,
  NoticeBlockObjectSchema,
  ErrorBlockObjectSchema,
  InteractionBlockObjectSchema,
  ActionResultBlockObjectSchema,
  PaginationBlockObjectSchema,
  CompositeBlockObjectSchema
])

type RawAgentUIBlock = z.infer<typeof RawAgentUIBlockSchema>

function refineBlock(block: RawAgentUIBlock, context: z.RefinementCtx, at: (string | number)[]): void {
  const issue = (message: string, key: string): void => {
    context.addIssue({ code: z.ZodIssueCode.custom, message, path: [...at, key] })
  }
  if (block.type === 'text') {
    const markdownError = block.format === 'markdown'
      ? restrictedMarkdownError(block.text)
      : containsRawHtml(block.text) ? 'text blocks must not contain raw HTML' : null
    if (markdownError !== null) {
      issue(markdownError, 'text')
    }
  }

  if (block.type === 'entity_list') {
    if (block.items.some(item => item.entity_ref.resource !== block.entity_type)) {
      issue('entity resource must match entity_type', 'items')
    }
    const resultSetId = block.result_set_id ?? null
    if (block.items.some(item => (item.entity_ref.result_set_id ?? null) !== resultSetId)) {
      issue('entity result_set_id must match list result_set_id', 'items')
    }
  }

  if (block.type === 'table') {
    const columnKeys = block.columns.map(column => column.key)
    if (new Set(columnKeys).size !== columnKeys.length) {
      issue('table column keys must be unique', 'columns')
    }
    const allowedKeys = new Set(columnKeys)
    if (block.rows.some(row => row.cells.some(cell => !allowedKeys.has(cell.column_key)))) {
      issue('table row references an unknown column_key', 'rows')
    }
  }

  if (block.type === 'process') {
    const keys = block.items.map(item => item.key)
    if (new Set(keys).size !== keys.length) {
      issue('process item keys must be unique', 'items')
    }
  }

  if (block.type === 'pagination') {
    if (block.range_end < block.range_start) {
      issue('range_end cannot be less than range_start', 'range_end')
    }
    if (block.total != null && block.range_end > block.total) {
      issue('range_end cannot exceed total', 'range_end')
    }
  }
  if (block.type === 'chart') {
    const primaryIndices = block.series
      .map((item, idx) => (item.role === 'primary' ? idx : -1))
      .filter(idx => idx !== -1)
    if (primaryIndices.length !== 1 || primaryIndices[0] !== 0) {
      issue('chart series must have exactly one primary series at index 0', 'series')
    }
    if ((block.chart_type === 'donut' || block.chart_type === 'funnel') && block.series.length !== 1) {
      issue(`${block.chart_type} chart must have exactly one series`, 'series')
    }
    const seriesKeys = block.series.map(item => item.key)
    if (new Set(seriesKeys).size !== seriesKeys.length) {
      issue('chart series keys must be unique', 'series')
    }
    if ((block.target_value == null) !== (block.target_display == null)) {
      issue('target_display is required exactly when target_value is set', 'target_display')
    }
    if (block.target_label != null && block.target_value == null) {
      issue('target_label requires target_value', 'target_label')
    }
    const start = parseIsoDate(block.provenance.time_window.start)
    const end = parseIsoDate(block.provenance.time_window.end)
    const maxSpan = block.chart_type === 'line' ? 730 : 366
    if (start !== null && end !== null && (end.getTime() - start.getTime()) / 86_400_000 > maxSpan) {
      issue(`${block.chart_type} chart provenance time_window exceeds ${maxSpan} days`, 'provenance')
    }
    let axisLen = 0
    if (block.chart_type === 'line') {
      if (block.categories != null) {
        issue('line chart must not include categories', 'categories')
      }
      if (!block.points || block.points.length === 0 || block.points.length > 100) {
        issue('line chart requires 1 to 100 points', 'points')
      } else {
        const dates = block.points.map(point => parseIsoDate(point.key))
        for (let i = 0; i < dates.length - 1; i++) {
          const current = dates[i]
          const next = dates[i + 1]
          if (current !== null && current !== undefined && next !== null && next !== undefined && current.getTime() >= next.getTime()) {
            issue('line chart points must be strictly ascending and unique', 'points')
            break
          }
        }
        axisLen = block.points.length
      }
    } else {
      if (block.points != null) {
        issue(`${block.chart_type} chart must not include points`, 'points')
      }
      const maxCategories =
        block.chart_type === 'bar' || block.chart_type === 'horizontal_bar'
          ? 50
          : block.chart_type === 'donut'
            ? 6
            : 8
      if (!block.categories || block.categories.length === 0 || block.categories.length > maxCategories) {
        issue(`${block.chart_type} chart requires 1 to ${maxCategories} categories`, 'categories')
      } else {
        const categoryKeys = block.categories.map(cat => cat.key)
        if (new Set(categoryKeys).size !== categoryKeys.length) {
          issue('chart category keys must be unique', 'categories')
        }
        if (block.drilldown_action_template == null && block.categories.some(cat => cat.drilldown_action_id != null)) {
          issue('drilldown_action_id requires drilldown_action_template', 'categories')
        }
        axisLen = block.categories.length
      }
    }
    if (block.bucket_tones != null && axisLen > 0 && block.bucket_tones.length !== axisLen) {
      issue('bucket_tones length must match categories or points length', 'bucket_tones')
    }
    if (block.funnel_steps != null) {
      if (block.chart_type !== 'funnel') {
        issue('funnel_steps is only valid for funnel charts', 'funnel_steps')
      } else if (axisLen > 0 && block.funnel_steps.length !== axisLen) {
        issue('funnel_steps length must match funnel categories length', 'funnel_steps')
      }
    }
    if (axisLen > 0 && block.series.some(item => item.values.length !== axisLen)) {
      issue('each chart series values length must match categories or points length', 'series')
    }
  }

  if (block.type === 'interaction') validateInteractionBlock(block, context)
  if (block.type === 'composite') {
    block.blocks.forEach((part, index) => refineBlock(part, context, [...at, 'blocks', index]))
  }
}

export const AgentUIBlockSchema = RawAgentUIBlockSchema.superRefine((block, context) => refineBlock(block, context, []))

export type AgentUIBlock = z.infer<typeof AgentUIBlockSchema>
export type AgentUIRenderableBlock = Exclude<AgentUIBlock, { type: 'composite' }>

/** A composite is one display slot; renderers walk its parts in place. */
export const flattenAgentUIBlocks = (blocks: readonly AgentUIBlock[]): AgentUIRenderableBlock[] => (
  blocks.flatMap((block) => block.type === 'composite' ? block.blocks : [block])
)
