import request from '@/utils/request'
import { MetricRequestViewSchema, type MetricRequestView } from '@/schemas/assistantMetricRequest'

export async function listMetricRequests(status?: string): Promise<MetricRequestView[]> {
  // eslint-disable-next-line crmwolf/require-zod-schema -- parsed below
  const payload: unknown = await request.get(
    '/v1/assistant/metric-requests',
    { params: status !== undefined && status !== '' ? { status } : undefined }
  )
  return MetricRequestViewSchema.array().parse(payload)
}

export async function approveMetricRequest(publicId: string, note = ''): Promise<MetricRequestView> {
  // eslint-disable-next-line crmwolf/require-zod-schema -- parsed below
  const payload: unknown = await request.post(`/v1/assistant/metric-requests/${encodeURIComponent(publicId)}/approve`, { note })
  return MetricRequestViewSchema.parse(payload)
}

export async function rejectMetricRequest(publicId: string, note = ''): Promise<MetricRequestView> {
  // eslint-disable-next-line crmwolf/require-zod-schema -- parsed below
  const payload: unknown = await request.post(`/v1/assistant/metric-requests/${encodeURIComponent(publicId)}/reject`, { note })
  return MetricRequestViewSchema.parse(payload)
}
