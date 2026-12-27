import { z } from 'zod'

export const SearchEntityTypeSchema = z.enum([
  'customer',
  'contact',
  'opportunity',
  'contract',
  'invoice',
])
export type SearchEntityType = z.infer<typeof SearchEntityTypeSchema>

export const SearchFilterTypeSchema = z.enum([
  'all',
  'customer',
  'contact',
  'opportunity',
  'contract',
  'invoice',
])
export type SearchFilterType = z.infer<typeof SearchFilterTypeSchema>

export const OpenTargetTypeSchema = z.enum([
  'customer',
  'opportunity',
  'contract',
  'invoice',
])
export type OpenTargetType = z.infer<typeof OpenTargetTypeSchema>

export const RecentEntityTypeSchema = z.enum([
  'customer',
  'contact',
  'opportunity',
  'contract',
  'invoice',
  'deal_journey',
])
export type RecentEntityType = z.infer<typeof RecentEntityTypeSchema>

export const RecentOpenTargetTypeSchema = z.enum([
  'customer',
  'opportunity',
  'contract',
  'invoice',
  'deal_journey',
])
export type RecentOpenTargetType = z.infer<typeof RecentOpenTargetTypeSchema>

export const SearchBadgeToneSchema = z.enum([
  'brand',
  'info',
  'success',
  'warning',
  'danger',
  'neutral',
])
export type SearchBadgeTone = z.infer<typeof SearchBadgeToneSchema>

export const ActivityMatchSourceSchema = z.enum(['keyword', 'hybrid', 'semantic'])
export type ActivityMatchSource = z.infer<typeof ActivityMatchSourceSchema>

export const HighlightRangeSchema = z.object({
  start: z.number().int().nonnegative(),
  end: z.number().int().nonnegative(),
})
export type HighlightRange = z.infer<typeof HighlightRangeSchema>

export const SearchBadgeSchema = z.object({
  label: z.string(),
  tone: SearchBadgeToneSchema.default('neutral'),
})
export type SearchBadge = z.infer<typeof SearchBadgeSchema>

export const SubtitleSegmentSchema = z.object({
  text: z.string(),
  highlights: z.array(HighlightRangeSchema).default([]),
  mono: z.boolean().default(false),
})
export type SubtitleSegment = z.infer<typeof SubtitleSegmentSchema>

export const QuickSearchItemSchema = z.object({
  entity_type: SearchEntityTypeSchema,
  entity_id: z.string(),
  open_target_type: OpenTargetTypeSchema,
  open_target_id: z.string(),
  open_hint: z.string().nullable().optional(),
  title: z.string(),
  title_highlights: z.array(HighlightRangeSchema).default([]),
  title_tag: z.string().nullable().optional(),
  code: z.string().nullable().optional(),
  code_highlights: z.array(HighlightRangeSchema).default([]),
  matched_alias: z.string().nullable().optional(),
  matched_alias_highlights: z.array(HighlightRangeSchema).default([]),
  subtitle_parts: z.array(SubtitleSegmentSchema).default([]),
  badge: SearchBadgeSchema.nullable().optional(),
  monogram: z.string().nullable().optional(),
})
export type QuickSearchItem = z.infer<typeof QuickSearchItemSchema>

export const QuickSearchCountsSchema = z.object({
  all: z.number().int().nonnegative().default(0),
  customer: z.number().int().nonnegative().default(0),
  contact: z.number().int().nonnegative().default(0),
  opportunity: z.number().int().nonnegative().default(0),
  contract: z.number().int().nonnegative().default(0),
  invoice: z.number().int().nonnegative().default(0),
})
export type QuickSearchCounts = z.infer<typeof QuickSearchCountsSchema>

export const QuickSearchGroupSchema = z.object({
  entity_type: SearchEntityTypeSchema,
  label: z.string(),
  total: z.number().int().nonnegative(),
  items: z.array(QuickSearchItemSchema).default([]),
})
export type QuickSearchGroup = z.infer<typeof QuickSearchGroupSchema>

export const QuickSearchResponseSchema = z.object({
  query: z.string(),
  selected_type: SearchFilterTypeSchema.default('all'),
  counts: QuickSearchCountsSchema,
  groups: z.array(QuickSearchGroupSchema).default([]),
})
export type QuickSearchResponse = z.infer<typeof QuickSearchResponseSchema>

export const ActivitySearchItemSchema = z.object({
  activity_id: z.number().int(),
  customer_public_id: z.string(),
  customer_name: z.string(),
  customer_monogram: z.string(),
  activity_kind: z.string(),
  activity_kind_label: z.string(),
  is_meeting: z.boolean().default(false),
  match_source: ActivityMatchSourceSchema,
  occurred_at: z.string(),
  author_name: z.string().nullable().optional(),
  snippet: z.string(),
  highlight_terms: z.array(z.string()).default([]),
})
export type ActivitySearchItem = z.infer<typeof ActivitySearchItemSchema>

export const ActivitySearchResponseSchema = z.object({
  query: z.string(),
  mode_used: z.enum(['hybrid', 'keyword']),
  degraded_reason: z.string().nullable().optional(),
  scope_label: z.string(),
  total: z.number().int().nonnegative().default(0),
  items: z.array(ActivitySearchItemSchema).default([]),
})
export type ActivitySearchResponse = z.infer<typeof ActivitySearchResponseSchema>

export const RecentViewItemSchema = z.object({
  entity_type: RecentEntityTypeSchema,
  entity_id: z.string(),
  open_target_type: RecentOpenTargetTypeSchema,
  open_target_id: z.string(),
  open_customer_id: z.string().nullable().optional(),
  title: z.string(),
  subtitle: z.string(),
  code: z.string().nullable().optional(),
  badge: SearchBadgeSchema.nullable().optional(),
  monogram: z.string().nullable().optional(),
  viewed_at: z.string(),
})
export type RecentViewItem = z.infer<typeof RecentViewItemSchema>

export const RecentViewsResponseSchema = z.object({
  items: z.array(RecentViewItemSchema).default([]),
})
export type RecentViewsResponse = z.infer<typeof RecentViewsResponseSchema>

export const RecordRecentViewResponseSchema = z.object({
  recorded: z.boolean(),
})
export type RecordRecentViewResponse = z.infer<typeof RecordRecentViewResponseSchema>
