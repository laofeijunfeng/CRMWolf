import request from '@/utils/request'
import {
  MetricRequestDecisionSchema,
  MetricRequestViewSchema,
  type MetricRequestView
} from '@/schemas/assistantMetricRequest'

const metricRequestPath = (publicId: string): string => `/v1/assistant/metric-requests/${encodeURIComponent(publicId)}`

export async function listMetricRequests(status?: string): Promise<MetricRequestView[]> {
  // eslint-disable-next-line crmwolf/require-zod-schema -- parsed below
  const payload: unknown = await request.get(
    '/v1/assistant/metric-requests',
    { params: status !== undefined && status !== '' ? { status } : undefined }
  )
  return MetricRequestViewSchema.array().parse(payload)
}

/** 本人在本团队提交的口径申请：状态与处理结果，不含别人的。 */
export async function listMyMetricRequests(): Promise<MetricRequestView[]> {
  // eslint-disable-next-line crmwolf/require-zod-schema -- parsed below
  const payload: unknown = await request.get('/v1/assistant/metric-requests/mine')
  return MetricRequestViewSchema.array().parse(payload)
}

export async function approveMetricRequest(publicId: string, note = ''): Promise<MetricRequestView> {
  const body = MetricRequestDecisionSchema.parse({ note })
  // eslint-disable-next-line crmwolf/require-zod-schema -- parsed below
  const payload: unknown = await request.post(`${metricRequestPath(publicId)}/approve`, body)
  return MetricRequestViewSchema.parse(payload)
}

/** 不通过必须带理由：提交人只从这一句知道该怎么改口径。 */
export async function rejectMetricRequest(publicId: string, note: string): Promise<MetricRequestView> {
  const body = MetricRequestDecisionSchema.parse({ note })
  // eslint-disable-next-line crmwolf/require-zod-schema -- parsed below
  const payload: unknown = await request.post(`${metricRequestPath(publicId)}/reject`, body)
  return MetricRequestViewSchema.parse(payload)
}

/** 停用已生效的口径：记下原因，助手遇到同样的门槛恢复询问。 */
export async function retireMetricRequest(publicId: string, note: string): Promise<MetricRequestView> {
  const body = MetricRequestDecisionSchema.parse({ note })
  // eslint-disable-next-line crmwolf/require-zod-schema -- parsed below
  const payload: unknown = await request.post(`${metricRequestPath(publicId)}/retire`, body)
  return MetricRequestViewSchema.parse(payload)
}
