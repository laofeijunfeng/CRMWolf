/**
 * 统一 API 错误处理工具
 * UI/UX Pro Max §8: error-clarity + error-recovery
 *
 * 职责：
 * - 统一处理 API 错误
 * - 根据错误类型提供清晰的原因和修复建议
 * - 符合 UI/UX Pro Max 规范
 */

import { toast } from 'vue-sonner'
import type { AxiosError } from 'axios'
import { z } from 'zod'
import { logger } from '@/utils/logger'
import { getCommandStatus, type CommandExecutionResponse } from '@/api/command'

/**
 * 错误类型枚举
 */
export enum ApiErrorType {
  NETWORK = 'network',
  SERVER = 'server',
  AUTH = 'auth',
  BUSINESS = 'business',
  DATA_CONTRACT = 'data_contract',
  UNKNOWN = 'unknown',
}

/**
 * API 错误信息接口
 */
export interface ApiErrorInfo {
  type: ApiErrorType
  title: string
  description: string
}

/**
 * 判断写入请求是否处于结果未知状态。
 *
 * 请求可能已经在服务端提交成功，但客户端在收到响应前发生超时或断网。
 * 这类错误不能直接引导用户重新创建数据，应优先通过业务幂等键确认最终状态。
 */
export function isOutcomeUnknown(error: unknown): boolean {
  if (typeof error !== 'object' || error === null) return false

  const candidate = error as { code?: string; message?: string }
  const message = candidate.message?.toLowerCase() ?? ''

  return (
    candidate.code === 'ECONNABORTED' ||
    candidate.code === 'ERR_NETWORK' ||
    message.includes('timeout') ||
    message.includes('network error')
  )
}

/**
 * 判断结果确认接口是否因为记录尚未可见而返回 404。
 * 仅对该情况做短暂重试，避免把真实权限/服务端错误隐藏起来。
 */
export function isNotFoundError(error: unknown): boolean {
  if (typeof error !== 'object' || error === null) return false

  const response = (error as { response?: { status?: number } }).response
  return response?.status === 404
}

/**
 * 写入请求结果仍未确认时的统一提示。保留当前表单和幂等键，避免用户重复创建。
 */
export function handleOutcomeUnknown(context = '回款登记'): void {
  toast.warning('登记结果暂未确认', {
    description: `${context}请求可能已提交，系统暂时无法确认最终状态。请稍后点击重试，不要重复填写或提交。`,
  })
}

export interface ReusedOperationRecord {
  /** What the earlier submit created, as the person names it. */
  name: string
  /** Where to see it; without one the warning only names the record. */
  href?: string
}

/**
 * 同一个操作号带了不同内容时，服务端指回第一次的提交。把那一次的结果读出来告诉用户：
 * 那一条已经创建，这次改过的内容没有保存。读不到那一次的结果时返回 false，调用方按结果未知处理。
 */
export async function reportReusedOperation(
  operationId: string,
  describe: (data: unknown) => ReusedOperationRecord,
): Promise<boolean> {
  let result: CommandExecutionResponse
  try {
    result = await getCommandStatus(operationId)
  } catch {
    return false
  }
  if (result.status !== 'SUCCEEDED') return false
  const created = describe(result.data)
  toast.warning('上次提交已经创建，这次修改的内容没有保存', {
    description: `已创建：${created.name}`,
    ...(created.href === undefined ? {} : {
      action: {
        label: '查看已创建的记录',
        onClick: (): void => { window.open(created.href, '_blank', 'noopener,noreferrer') },
      },
    }),
  })
  return true
}

const duplicateRecordResponseSchema = z.object({
  error_code: z.literal('DUPLICATE_RECORD'),
  detail: z.string(),
  duplicate: z.object({
    entity: z.enum(['contact', 'invoice_title', 'deployment_info']),
    existing_id: z.number().int(),
    existing_name: z.string(),
  }),
})

export interface DuplicateRecordError {
  entity: 'contact' | 'invoice_title' | 'deployment_info'
  existingId: number
  existingName: string
  /** 后端给出的完整提示，已包含已有记录的名称。 */
  detail: string
}

/**
 * 解析客户下联系人 / 开票抬头 / 部署信息重复时的 409 响应；其他错误返回 null。
 */
export function parseDuplicateRecordError(error: unknown): DuplicateRecordError | null {
  if (typeof error !== 'object' || error === null || !('response' in error)) return null
  const { response } = error as { response?: { status?: unknown; data?: unknown } }
  if (response?.status !== 409) return null
  const parsed = duplicateRecordResponseSchema.safeParse(response.data)
  if (!parsed.success) return null
  return {
    entity: parsed.data.duplicate.entity,
    existingId: parsed.data.duplicate.existing_id,
    existingName: parsed.data.duplicate.existing_name,
    detail: parsed.data.detail,
  }
}

/**
 * Axios 响应数据接口
 */
interface AxiosResponseData {
  detail?: string
  message?: string
}

/**
 * 分析错误类型
 */
function analyzeError(error: unknown): ApiErrorInfo {
  // 默认错误信息
  const defaultError: ApiErrorInfo = {
    type: ApiErrorType.UNKNOWN,
    title: '操作失败',
    description: '请稍后重试',
  }

  if (!(error instanceof Error)) {
    return defaultError
  }

  const errorMsg = error.message.toLowerCase()

  // 检查是否为 ZodError（数据验证错误）
  // 使用多种方式检测：name 属性、errors 属性、原型链
  const isZodError =
    error.name === 'ZodError' ||
    'errors' in error ||
    (error.constructor?.name === 'ZodError') ||
    errorMsg.includes('zoderror') ||
    errorMsg.includes('validation')

  if (isZodError) {
    // 打印详细的 Zod 错误信息以便调试
    logger.error('[ErrorHandler]', '响应数据格式异常（ZodError）', { error })
    return {
      type: ApiErrorType.DATA_CONTRACT,
      title: '数据格式异常',
      description: '接口响应与前端数据定义不一致，请刷新后重试',
    }
  }

  // 检查是否为 Axios 错误（需要有 response 或 config 属性）
  const isAxiosError = 'response' in error || 'config' in error
  if (!isAxiosError) {
    return {
      ...defaultError,
      description: errorMsg || defaultError.description,
    }
  }

  const axiosError = error as AxiosError<AxiosResponseData>
  const status = axiosError.response?.status

  // 网络错误（无响应）
  if (!axiosError.response) {
    return {
      type: ApiErrorType.NETWORK,
      title: '网络连接失败',
      description: '网络不稳定或服务器无响应，请检查网络后重试',
    }
  }

  // 网络错误（错误消息包含关键词）
  if (
    errorMsg.includes('network') ||
    errorMsg.includes('fetch') ||
    errorMsg.includes('timeout') ||
    errorMsg.includes('err_network')
  ) {
    return {
      type: ApiErrorType.NETWORK,
      title: '网络连接失败',
      description: '网络不稳定或服务器无响应，请检查网络后重试',
    }
  }

  // 服务器错误 (5xx)
  if (status !== undefined && status >= 500) {
    return {
      type: ApiErrorType.SERVER,
      title: '服务器错误',
      description: '服务器暂时无法处理请求，请稍后重试',
    }
  }

  // 认证错误 (401)
  if (status === 401) {
    return {
      type: ApiErrorType.AUTH,
      title: '登录已过期',
      description: '请重新登录',
    }
  }

  // 业务错误 (400/422) - 通常有具体的错误信息
  if (status === 400 || status === 422) {
    const detail = axiosError.response?.data?.detail ?? axiosError.response?.data?.message
    return {
      type: ApiErrorType.BUSINESS,
      title: '操作失败',
      description: detail ?? (errorMsg !== '' ? errorMsg : '请检查输入后重试'),
    }
  }

  // 其他错误
  return {
    ...defaultError,
    description: errorMsg || defaultError.description,
  }
}

/**
 * 统一 API 错误处理函数
 *
 * @param error - 错误对象
 * @param context - 操作上下文（如"登录"、"注册"）
 * @param customMessages - 自定义错误消息（根据错误消息关键词匹配）
 *
 * @example
 * // 基本用法
 * catch (error) {
 *   handleApiError(error, '登录')
 * }
 *
 * @example
 * // 自定义错误消息
 * catch (error) {
 *   handleApiError(error, '登录', {
 *     'password': { title: '密码错误', description: '请检查密码或尝试重置' },
 *     'email': { title: '邮箱未注册', description: '请检查邮箱或切换注册' },
 *   })
 * }
 */
export function handleApiError(
  error: unknown,
  context?: string,
  customMessages?: Record<string, { title: string; description: string }>
): void {
  // 1. 先检查自定义错误消息
  if (error instanceof Error && customMessages) {
    const errorMsg = error.message.toLowerCase()

    for (const [keyword, message] of Object.entries(customMessages)) {
      if (errorMsg.includes(keyword.toLowerCase())) {
        // UI/UX Pro Max §8: toast-accessibility
        // vue-sonner 默认使用 aria-live="polite"，符合无障碍要求
        toast.error(message.title, {
          description: message.description,
          // 自动 4 秒消失，符合 §8 toast-dismiss
        })
        return
      }
    }
  }

  // 2. 分析错误类型
  const errorInfo = analyzeError(error)

  // 3. 添加上下文信息
  let title = errorInfo.title
  if (context !== undefined && context !== '' && errorInfo.type === ApiErrorType.BUSINESS) {
    title = `${context}失败`
  }

  // 4. 显示错误提示
  // UI/UX Pro Max §8: toast-accessibility
  // vue-sonner 默认使用 aria-live="polite"，符合无障碍要求
  toast.error(title, {
    description: errorInfo.description,
    // 自动 4 秒消失，符合 §8 toast-dismiss
  })
}

/**
 * 网络错误专用处理
 * 用于快速处理网络错误，不需要传入 error 对象
 */
export function handleNetworkError(): void {
  toast.error('网络连接失败', {
    description: '网络不稳定或服务器无响应，请检查网络后重试',
  })
}

/**
 * 服务器错误专用处理
 */
export function handleServerError(): void {
  toast.error('服务器错误', {
    description: '服务器暂时无法处理请求，请稍后重试',
  })
}
