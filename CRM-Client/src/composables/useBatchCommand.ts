/**
 * Shared durable command execution + timeout polling helper for CRM-318 batch dialogs.
 * Reuses the same operationId / idempotencyKey on retries and polls /v1/operations/{id}
 * if the response is PENDING or lost due to network/timeout.
 */
import { ref, type Ref } from 'vue'
import {
  createCommandRequestOptions,
  isNetworkOrTimeoutError,
  isPendingCommandResponse,
  operationIdFromError,
  pollCommandStatus,
  reusedOperationIdFromError,
  type CommandExecutionResponse,
  type CommandRequestOptions,
} from '@/api/command'
import {
  BatchActionSummaryResponseSchema,
  type BatchActionSummaryResponse,
} from '@/schemas/batchAction'
import { extractInlineEditErrorMessage } from '@/composables/useInlineEdit'

export interface BatchActionBarItem {
  key: string
  label: string
  variant?: 'primary' | 'secondary'
  disabled?: boolean
}

export interface UseBatchCommandReturn {
  submitting: Ref<boolean>
  submitError: Ref<string>
  receipt: Ref<BatchActionSummaryResponse | null>
  pendingOperationId: Ref<string | null>
  reset: () => void
  execute: (
    runner: (options: CommandRequestOptions) => Promise<CommandExecutionResponse>,
  ) => Promise<BatchActionSummaryResponse | null>
}

export function useBatchCommand(): UseBatchCommandReturn {
  const submitting = ref(false)
  const submitError = ref('')
  const receipt = ref<BatchActionSummaryResponse | null>(null)
  const pendingOperationId = ref<string | null>(null)
  let activeOptions: CommandRequestOptions | null = null

  function reset(): void {
    submitting.value = false
    submitError.value = ''
    receipt.value = null
    pendingOperationId.value = null
    activeOptions = null
  }

  function parseReceipt(response: CommandExecutionResponse): BatchActionSummaryResponse | null {
    if (response.data === null || response.data === undefined) return null
    const parsed = BatchActionSummaryResponseSchema.safeParse(response.data)
    return parsed.success ? parsed.data : null
  }

  async function resolveByPolling(operationId: string): Promise<BatchActionSummaryResponse | null> {
    pendingOperationId.value = operationId
    const polled = await pollCommandStatus(operationId, { attempts: 10, intervalMs: 600 })
    if (polled.status === 'PENDING') {
      submitError.value = `批量操作仍在后台处理中（操作号：${operationId}），请稍后刷新列表确认结果`
      return null
    }
    const summary = parseReceipt(polled)
    if (summary) {
      receipt.value = summary
      pendingOperationId.value = null
      activeOptions = null
      return summary
    }
    const polledMsg = polled.error?.message
    submitError.value = polledMsg !== undefined && polledMsg !== ''
      ? polledMsg
      : `批量操作状态异常（${polled.status}），请刷新列表核对`
    return null
  }

  async function execute(
    runner: (options: CommandRequestOptions) => Promise<CommandExecutionResponse>,
  ): Promise<BatchActionSummaryResponse | null> {
    if (submitting.value) return null
    submitting.value = true
    submitError.value = ''
    if (activeOptions === null) {
      activeOptions = createCommandRequestOptions()
    }
    const currentOptions = activeOptions

    try {
      const response = await runner(currentOptions)
      if (response.status === 'PENDING') {
        return await resolveByPolling(response.operation_id)
      }
      const summary = parseReceipt(response)
      if (summary) {
        receipt.value = summary
        pendingOperationId.value = null
        activeOptions = null
        return summary
      }
      const respMsg = response.error?.message
      submitError.value = respMsg !== undefined && respMsg !== ''
        ? respMsg
        : '批量操作未返回有效明细，请刷新列表确认'
      return null
    } catch (error) {
      const reusedOpId = reusedOperationIdFromError(error)
      if (reusedOpId !== null && reusedOpId !== '') {
        try {
          return await resolveByPolling(reusedOpId)
        } catch {
          submitError.value = `幂等请求已存在（操作号：${reusedOpId}），请刷新列表确认结果`
          return null
        }
      }

      const rawResponseData = (error as { response?: { data?: unknown } } | null)?.response?.data
      if (isPendingCommandResponse(rawResponseData)) {
        try {
          return await resolveByPolling(rawResponseData.detail.operation_id)
        } catch {
          submitError.value = '批量操作仍在执行中，请稍后刷新列表确认'
          return null
        }
      }

      const errorOpId = operationIdFromError(error)
      const opId = errorOpId ?? currentOptions.operationId
      if (isNetworkOrTimeoutError(error) && opId !== undefined && opId !== '') {
        try {
          return await resolveByPolling(opId)
        } catch {
          submitError.value = `网络超时，无法确认结果（操作号：${opId}）。请勿重复提交，刷新列表核对后再操作`
          return null
        }
      }

      // Non-network business/validation error: release command options so user can edit and retry
      activeOptions = null
      submitError.value = extractInlineEditErrorMessage(error, '批量操作失败，请稍后重试')
      return null
    } finally {
      submitting.value = false
    }
  }

  return {
    submitting,
    submitError,
    receipt,
    pendingOperationId,
    reset,
    execute,
  }
}
