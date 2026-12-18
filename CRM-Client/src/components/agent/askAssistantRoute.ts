import type { RouteLocationRaw } from 'vue-router'
import { ASSISTANT_CONTEXT_RECORD_KEY, type AssistantContextRecord, type AssistantContextRecordRef } from '@/components/sales-assistant/assistantContextRecord'

/**
 * 详情页「问助手」入口：助手页从 `ctx` 取回这条记录，本次会话默认带着它问答
 * （写入入口只认客户）。合同只有数字 id，调用方转成字符串。
 */
export const askAssistantRoute = (record: AssistantContextRecordRef): RouteLocationRaw => ({
  path: '/assistant',
  query: { ctx: `${record.kind}:${record.id}` }
})

/**
 * 记录名称不进地址栏：跳转前把「当前记录」连同名称放进 sessionStorage，助手页读到后清掉。
 * 写入失败（隐私模式、配额）不阻塞跳转，助手页仍可按地址栏里的 `ctx` 取回记录。
 */
export const stashContextRecord = (record: AssistantContextRecord): void => {
  try {
    sessionStorage.setItem(ASSISTANT_CONTEXT_RECORD_KEY, JSON.stringify({ ...record, at: Date.now() }))
  } catch {
    // 存储不可用时地址栏参数仍是回退。
  }
}
