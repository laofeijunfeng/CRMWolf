import type { z } from 'zod'
import type {
  AgentUIBlock,
  AgentUIValue,
  AnalysisContextItemSchema,
  ChartCategorySchema,
  ChartDashboardSaveSpecSchema,
  ChartFunnelStepSchema,
  ChartHeaderBadgeSchema,
  ChartPointSchema,
  ChartSeriesSchema,
  ChartSnapshotMetaSchema,
  ChartToneSchema,
  DrilldownTemplateSchema,
  QueryRefinementActionSchema,
  RefinementPatch,
  RefinementPatchOp,
  UIAnalyticsTimeWindowSchema,
  UIProvenanceMetadataSchema,
  UIVerifyRouteSchema,
} from '@/schemas/agent-contracts'

export type ChartBlock = Extract<AgentUIBlock, { type: 'chart' }>
export type ChartType = ChartBlock['chart_type']
export type ChartSeries = z.infer<typeof ChartSeriesSchema>
export type ChartCategory = z.infer<typeof ChartCategorySchema>
export type ChartPoint = z.infer<typeof ChartPointSchema>
export type ChartTone = z.infer<typeof ChartToneSchema>
export type ChartHeaderBadge = z.infer<typeof ChartHeaderBadgeSchema>
export type ChartFunnelStep = z.infer<typeof ChartFunnelStepSchema>
export type ChartSnapshotMeta = z.infer<typeof ChartSnapshotMetaSchema>
export type ChartDashboardSaveSpec = z.infer<typeof ChartDashboardSaveSpecSchema>
export type DrilldownTemplate = z.infer<typeof DrilldownTemplateSchema>

export interface ChartDatum {
  index: number
  key: string
  label: string
  value: number
  display: string
  rawValue: AgentUIValue
  comparisonValue?: number | null | undefined
  comparisonDisplay?: string | null | undefined
  drilldownActionId?: string | null | undefined
  values: Record<string, number>
  displays: Record<string, string>
}

export type AnalyticsTimeWindow = z.infer<typeof UIAnalyticsTimeWindowSchema>
export type VerifyRoute = z.infer<typeof UIVerifyRouteSchema>
export type ProvenanceMetadata = z.infer<typeof UIProvenanceMetadataSchema>

export type AnalysisContextBlock = Extract<AgentUIBlock, { type: 'analysis_context' }>
export type AnalysisContextChip = z.infer<typeof AnalysisContextItemSchema>

export type QueryRefinementAction = z.infer<typeof QueryRefinementActionSchema>
export type { RefinementPatch, RefinementPatchOp }
