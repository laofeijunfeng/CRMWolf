import { isAxiosError } from 'axios'
import { ZodError } from 'zod'

export const LOGIN_EXPIRED_MESSAGE = '登录已过期，请重新登录后重试。'

export type ConversationLoadErrorKind = 'network' | 'server' | 'unknown' | 'contract' | 'schema_mismatch' | 'auth' | 'rejected'

export interface ConversationLoadError {
  kind: ConversationLoadErrorKind
  status: number | null
  errorCode: string | null
  /** Backend explanation; only shown when the policy allows it. */
  detail: string
  /** Dotted paths of fields that failed the response contract. */
  issuePaths: string[]
}

export interface ConversationLoadPolicy {
  title: string
  actionLabel: string
  action: 'retry' | 'reload'
  /** Automatic retries after the first failure; null keeps backing off until the connection returns. */
  autoRetries: number | null
  showDetail: boolean
}

export const CONVERSATION_LOAD_POLICIES: Record<ConversationLoadErrorKind, ConversationLoadPolicy> = {
  network: { title: '网络已断开，已有内容不会丢失，恢复后会自动同步。', actionLabel: '重试连接', action: 'retry', autoRetries: null, showDetail: false },
  server: { title: '销售助手暂时不可用，请稍后重试。', actionLabel: '重试', action: 'retry', autoRetries: 2, showDetail: false },
  unknown: { title: '会话加载失败，请稍后重试。', actionLabel: '重试', action: 'retry', autoRetries: 0, showDetail: false },
  // A newer server cannot be fixed by asking it again; only a fresh client bundle can.
  contract: { title: '页面版本已更新，请刷新页面后重试。', actionLabel: '刷新页面', action: 'reload', autoRetries: 0, showDetail: false },
  schema_mismatch: { title: '系统维护升级中，请稍后重试或联系管理员。', actionLabel: '重试', action: 'retry', autoRetries: 0, showDetail: false },
  auth: { title: LOGIN_EXPIRED_MESSAGE, actionLabel: '重试', action: 'retry', autoRetries: 0, showDetail: false },
  rejected: { title: '无法加载当前对话。', actionLabel: '重试', action: 'retry', autoRetries: 0, showDetail: true },
}

const REJECTED_STATUSES: ReadonlySet<number> = new Set([400, 403, 404, 409, 422])
const GATEWAY_STATUSES: ReadonlySet<number> = new Set([502, 503, 504])

/** The backend's human-readable `detail`, either a string or `{ message }`. */
export const responseDetail = (data: unknown): string => {
  if (data === null || typeof data !== 'object' || !('detail' in data)) return ''
  const { detail } = data
  if (typeof detail === 'string') return detail
  if (detail !== null && typeof detail === 'object' && 'message' in detail && typeof detail.message === 'string') return detail.message
  return ''
}

const responseErrorCode = (data: unknown): string | null => (
  data !== null && typeof data === 'object' && 'error_code' in data && typeof data.error_code === 'string' ? data.error_code : null
)

const failureKind = (error: unknown, status: number | null, errorCode: string | null, online: boolean): ConversationLoadErrorKind => {
  // Schema drift arrives as HTTP 500, so it must win over the generic server class.
  if (errorCode === 'DATABASE_SCHEMA_MISMATCH') return 'schema_mismatch'
  if (status === 401) return 'auth'
  if (status !== null && REJECTED_STATUSES.has(status)) return 'rejected'
  if (!online || (isAxiosError(error) && status === null) || (status !== null && GATEWAY_STATUSES.has(status))) return 'network'
  if (status !== null && status >= 500) return 'server'
  return 'unknown'
}

export const classifyConversationLoadError = (error: unknown, online = navigator.onLine): ConversationLoadError => {
  if (error instanceof ZodError) {
    return { kind: 'contract', status: null, errorCode: null, detail: '', issuePaths: error.issues.map((issue) => issue.path.join('.')) }
  }
  const response = isAxiosError(error) ? error.response : undefined
  const status = response?.status ?? null
  const data: unknown = response?.data
  const errorCode = responseErrorCode(data)
  return { kind: failureKind(error, status, errorCode, online), status, errorCode, detail: responseDetail(data), issuePaths: [] }
}
