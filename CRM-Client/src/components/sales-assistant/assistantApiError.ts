import { isAxiosError } from 'axios'
import { responseDetail } from '@/components/sales-assistant/conversationLoadError'

/** HTTP 状态码；网络错误与非 axios 错误返回 null。 */
export const assistantApiErrorStatus = (error: unknown): number | null => (
  isAxiosError(error) ? error.response?.status ?? null : null
)

/** 服务端给出的中文 `detail`；没有可用说明时回退到调用方的兜底文案。 */
export const assistantApiErrorDetail = (error: unknown, fallback: string): string => {
  if (!isAxiosError(error)) return fallback
  return responseDetail(error.response?.data) || fallback
}
