import { getCurrentScope, onScopeDispose, ref, type ComputedRef, type Ref } from 'vue'
import axios from 'axios'
import type { SummaryMetric } from '@/api/viewPreference'
import {
  listSummaryApi,
  serializeListSummaryRequest,
  type ColumnSummaryStats,
  type ListSummaryRequest,
  type ListSummaryResource,
  type ListSummaryResponse,
  type SummaryColumnKind,
} from '@/api/listSummary'
import { formatCurrency } from '@/utils/format'

export const SUMMARY_METRIC_LABELS: Record<SummaryMetric, string> = {
  sum: '合计',
  avg: '平均值',
  max: '最大值',
  min: '最小值',
  empty_count: '未填数',
  filled_count: '已填数',
  none: '不显示此列汇总',
}

export const SUMMARY_METRIC_PREFIXES: Record<SummaryMetric, string> = {
  sum: '合计',
  avg: '均',
  max: '最大',
  min: '最小',
  empty_count: '未填',
  filled_count: '已填',
  none: '',
}

const NUMERIC_SUMMARY_METRICS: readonly SummaryMetric[] = [
  'sum',
  'avg',
  'max',
  'min',
  'empty_count',
  'none',
]

const NON_NUMERIC_SUMMARY_METRICS: readonly SummaryMetric[] = [
  'empty_count',
  'filled_count',
  'none',
]

const COMPACT_CURRENCY_THRESHOLD = 10000

const INTEGER_FORMATTER = new Intl.NumberFormat('zh-CN', {
  maximumFractionDigits: 0,
})

const NUMBER_FORMATTER = new Intl.NumberFormat('zh-CN', {
  maximumFractionDigits: 2,
})

const PERCENT_FORMATTER = new Intl.NumberFormat('zh-CN', {
  maximumFractionDigits: 1,
})

const COMPACT_WAN_FORMATTER = new Intl.NumberFormat('zh-CN', {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
})

const COMPACT_SMALL_CURRENCY_FORMATTER = new Intl.NumberFormat('zh-CN', {
  style: 'currency',
  currency: 'CNY',
  minimumFractionDigits: 0,
  maximumFractionDigits: 2,
})

export function getAvailableSummaryMetrics(kind: SummaryColumnKind): SummaryMetric[] {
  if (kind === 'currency' || kind === 'number' || kind === 'percent') {
    return [...NUMERIC_SUMMARY_METRICS]
  }
  return [...NON_NUMERIC_SUMMARY_METRICS]
}

export interface FormatSummaryMetricOptions {
  compact?: boolean | undefined
  unit?: string | undefined
}

export function formatSummaryMetricValue(
  stats: ColumnSummaryStats,
  metric: SummaryMetric,
  opts?: FormatSummaryMetricOptions,
): string {
  if (metric === 'none') {
    return ''
  }

  if (metric === 'empty_count' || metric === 'filled_count') {
    const count = metric === 'empty_count' ? stats.empty_count : stats.filled_count
    const unit = opts?.unit !== undefined && opts.unit !== '' ? opts.unit : '条'
    return `${INTEGER_FORMATTER.format(count)} ${unit}`
  }

  const raw = stats[metric]
  if (raw === null || !Number.isFinite(raw)) {
    return '—'
  }

  switch (stats.kind) {
    case 'currency': {
      if (opts?.compact === true) {
        const sign = raw < 0 ? '-' : ''
        const abs = Math.abs(raw)
        if (abs >= COMPACT_CURRENCY_THRESHOLD) {
          return `${sign}¥${COMPACT_WAN_FORMATTER.format(abs / COMPACT_CURRENCY_THRESHOLD)}万`
        }
        return COMPACT_SMALL_CURRENCY_FORMATTER.format(raw)
      }
      return formatCurrency(raw)
    }
    case 'percent':
      return `${PERCENT_FORMATTER.format(raw)}%`
    case 'number': {
      const formatted = NUMBER_FORMATTER.format(raw)
      if (opts?.unit !== undefined && opts.unit !== '') {
        return `${formatted} ${opts.unit}`
      }
      return formatted
    }
    case 'date':
    case 'text':
    case 'enum':
      return NUMBER_FORMATTER.format(raw)
  }
}

export interface UseListSummaryOptions {
  resource: ListSummaryResource
  getRequest: () => ListSummaryRequest
  enabled?: Ref<boolean> | ComputedRef<boolean> | undefined
}

export interface RefreshListSummaryOptions {
  force?: boolean | undefined
}

export interface UseListSummaryReturn {
  data: Ref<ListSummaryResponse | null>
  loading: Ref<boolean>
  error: Ref<string | null>
  refresh: (refreshOptions?: RefreshListSummaryOptions) => Promise<void>
  retry: () => Promise<void>
  reset: () => void
}

function buildSummaryQueryKey(requestPayload: ListSummaryRequest): string {
  const normalized = serializeListSummaryRequest(requestPayload)
  return JSON.stringify({
    tab: normalized.tab ?? null,
    task_kind: normalized.task_kind ?? null,
    due_window: normalized.due_window ?? null,
    search: normalized.search ?? null,
    customer_id: normalized.customer_id ?? null,
    filters: normalized.filters,
  })
}

function isCanceledRequestError(err: unknown): boolean {
  if (axios.isCancel(err)) return true
  if (err instanceof DOMException && err.name === 'AbortError') return true
  if (typeof err === 'object' && err !== null) {
    const candidate = err as { name?: unknown; code?: unknown }
    if (candidate.name === 'AbortError' || candidate.name === 'CanceledError') return true
    if (candidate.code === 'ERR_CANCELED') return true
  }
  return false
}

function extractSummaryErrorMessage(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const responseData: unknown = err.response?.data
    if (typeof responseData === 'object' && responseData !== null) {
      const record = responseData as Record<string, unknown>
      if (typeof record['detail'] === 'string' && record['detail'].trim() !== '') {
        return record['detail']
      }
      if (typeof record['message'] === 'string' && record['message'].trim() !== '') {
        return record['message']
      }
    }
  }
  if (err instanceof Error && err.message.trim() !== '') {
    return err.message
  }
  return '汇总加载失败'
}

export function useListSummary(options: UseListSummaryOptions): UseListSummaryReturn {
  const data = ref<ListSummaryResponse | null>(null)
  const loading = ref(false)
  const error = ref<string | null>(null)

  let requestSeq = 0
  let activeController: AbortController | null = null
  let inFlightKey: string | null = null
  let lastSucceededKey: string | null = null
  let lastRequestPayload: ListSummaryRequest | null = null

  function abortActiveRequest(): void {
    if (activeController !== null) {
      activeController.abort()
      activeController = null
    }
    inFlightKey = null
  }

  async function executeFetch(
    requestPayload: ListSummaryRequest,
    force: boolean,
  ): Promise<void> {
    if (options.enabled !== undefined && !options.enabled.value) {
      requestSeq += 1
      abortActiveRequest()
      loading.value = false
      return
    }

    const queryKey = buildSummaryQueryKey(requestPayload)
    lastRequestPayload = requestPayload

    if (!force) {
      if (inFlightKey === queryKey && loading.value) {
        return
      }
      if (lastSucceededKey === queryKey && error.value === null && data.value !== null) {
        return
      }
    }

    abortActiveRequest()
    const controller = new AbortController()
    activeController = controller
    inFlightKey = queryKey
    requestSeq += 1
    const currentSeq = requestSeq

    loading.value = true
    error.value = null

    try {
      const response = await listSummaryApi.fetchSummary(
        options.resource,
        requestPayload,
        { signal: controller.signal },
      )
      if (currentSeq !== requestSeq || controller.signal.aborted) {
        return
      }
      data.value = response
      lastSucceededKey = queryKey
      error.value = null
      loading.value = false
      inFlightKey = null
      activeController = null
    } catch (err: unknown) {
      if (currentSeq !== requestSeq) {
        return
      }
      if (controller.signal.aborted || isCanceledRequestError(err)) {
        loading.value = false
        inFlightKey = null
        activeController = null
        return
      }
      if (lastSucceededKey !== queryKey) {
        data.value = null
        lastSucceededKey = null
      }
      error.value = extractSummaryErrorMessage(err)
      loading.value = false
      inFlightKey = null
      activeController = null
    }
  }

  async function refresh(refreshOptions?: RefreshListSummaryOptions): Promise<void> {
    const requestPayload = options.getRequest()
    await executeFetch(requestPayload, refreshOptions?.force === true)
  }

  async function retry(): Promise<void> {
    const requestPayload = lastRequestPayload ?? options.getRequest()
    await executeFetch(requestPayload, true)
  }

  function reset(): void {
    requestSeq += 1
    abortActiveRequest()
    data.value = null
    loading.value = false
    error.value = null
    lastSucceededKey = null
    lastRequestPayload = null
  }

  if (getCurrentScope() !== undefined) {
    onScopeDispose(() => {
      requestSeq += 1
      abortActiveRequest()
    })
  }

  return {
    data,
    loading,
    error,
    refresh,
    retry,
    reset,
  }
}
