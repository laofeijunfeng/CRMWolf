import { z } from 'zod'
import request, { type RequestConfig } from '@/utils/request'

export type SummaryColumnKind = 'currency' | 'number' | 'percent' | 'date' | 'text' | 'enum'

export interface ColumnSummaryStats {
  kind: SummaryColumnKind
  sum: number | null
  avg: number | null
  max: number | null
  min: number | null
  empty_count: number
  filled_count: number
}

export interface ListSummaryResponse {
  total: number
  columns: Record<string, ColumnSummaryStats>
  hidden_columns: string[]
}

export type ListSummaryResource =
  | 'opportunities'
  | 'business_journeys'
  | 'customers'
  | 'contracts'
  | 'payment_plans'
  | 'payment_records'
  | 'invoices'
  | 'leads'
  | 'follow_up_tasks'

export interface ListSummaryFilterInput {
  field: string
  op: string
  value?: unknown
  id?: string
}

export interface ListSummaryFilterPayload {
  field: string
  op: string
  value?: unknown
}

export interface ListSummaryRequest {
  tab?: string | undefined
  task_kind?: string | undefined
  due_window?: string | null | undefined
  search?: string | null | undefined
  customer_id?: string | null | undefined
  filters: readonly ListSummaryFilterInput[]
}

export interface SerializedListSummaryRequest {
  tab?: string
  task_kind?: string
  due_window?: string | null
  search?: string | null
  customer_id?: string | null | undefined
  filters: ListSummaryFilterPayload[]
}

export const LIST_SUMMARY_ENDPOINTS: Record<ListSummaryResource, string> = {
  opportunities: '/v1/opportunities/summary',
  business_journeys: '/v1/business-journeys/summary',
  customers: '/v1/customers/summary',
  contracts: '/v1/contracts/summary',
  payment_plans: '/v1/payments/payment-plans/summary',
  payment_records: '/v1/payments/payment-records/summary',
  invoices: '/v1/invoice-applications/summary',
  leads: '/v1/leads/summary',
  follow_up_tasks: '/v1/follow-up-tasks/summary',
}

export const SummaryColumnKindSchema = z.enum([
  'currency',
  'number',
  'percent',
  'date',
  'text',
  'enum',
])

const NullableFiniteNumberSchema = z.preprocess(
  (value) => {
    if (value === null || value === undefined) return null
    if (typeof value === 'string') {
      const trimmed = value.trim()
      if (trimmed === '') return null
      const parsed = Number(trimmed)
      return Number.isFinite(parsed) ? parsed : value
    }
    return value
  },
  z.number().finite().nullable(),
)

export const ColumnSummaryStatsSchema: z.ZodType<ColumnSummaryStats, z.ZodTypeDef, unknown> = z.object({
  kind: SummaryColumnKindSchema,
  sum: NullableFiniteNumberSchema,
  avg: NullableFiniteNumberSchema,
  max: NullableFiniteNumberSchema,
  min: NullableFiniteNumberSchema,
  empty_count: z.number().int().nonnegative(),
  filled_count: z.number().int().nonnegative(),
})

export const ListSummaryResponseSchema: z.ZodType<ListSummaryResponse, z.ZodTypeDef, unknown> = z.object({
  total: z.number().int().nonnegative(),
  columns: z.record(z.string(), ColumnSummaryStatsSchema),
  hidden_columns: z.array(z.string()).default([]),
})

export function normalizeListSummaryFilters(
  filters: readonly ListSummaryFilterInput[],
): ListSummaryFilterPayload[] {
  return filters.map((item) => {
    const normalized: ListSummaryFilterPayload = {
      field: item.field,
      op: item.op,
    }
    if (item.value !== undefined) {
      normalized.value = item.value
    }
    return normalized
  })
}

export function serializeListSummaryRequest(
  payload: ListSummaryRequest,
): SerializedListSummaryRequest {
  const serialized: SerializedListSummaryRequest = {
    filters: normalizeListSummaryFilters(payload.filters),
  }
  if (payload.tab !== undefined) {
    serialized.tab = payload.tab
  }
  if (typeof payload.task_kind === 'string' && payload.task_kind.trim() !== '') {
    serialized.task_kind = payload.task_kind.trim()
  }
  if (typeof payload.due_window === 'string' && payload.due_window.trim() !== '') {
    serialized.due_window = payload.due_window.trim()
  }
  if (payload.search !== undefined) {
    serialized.search = payload.search
  }
  if (typeof payload.customer_id === 'string' && payload.customer_id.trim() !== '') {
    serialized.customer_id = payload.customer_id.trim()
  }
  return serialized
}

export const listSummaryApi = {
  fetchSummary(
    resource: ListSummaryResource,
    payload: ListSummaryRequest,
    config?: RequestConfig,
  ): Promise<ListSummaryResponse> {
    const endpoint = LIST_SUMMARY_ENDPOINTS[resource]
    const body = serializeListSummaryRequest(payload)
    const requestConfig: RequestConfig = {
      skipErrorNotification: true,
      ...config,
    }
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request
      .post<unknown>(endpoint, body, requestConfig)
      .then((data) => ListSummaryResponseSchema.parse(data))
  },
}
