import type { AgentUIBlock } from '@/schemas/agent-contracts'

export type ProcessBlock = Extract<AgentUIBlock, { type: 'process' }>
export type ProcessItem = ProcessBlock['items'][number]
export type ProcessItemStatus = ProcessItem['status']
export type ProcessItemCall = NonNullable<ProcessItem['calls']>[number]
export type ProcessItemCallStatus = ProcessItemCall['status']

/** 步骤行右侧的元信息：耗时、评分或状态词；tone 只给需要变色的状态词。 */
export interface ProcessItemMeta {
  text: string
  tone?: 'danger' | 'brand' | 'warning'
}

/** 宿主没有实时数据时，状态词由服务端给定的步骤状态推出。 */
export const processStatusLabel = (status: ProcessItemStatus): string => ({
  PENDING: '待执行',
  RUNNING: '执行中',
  COMPLETED: '已完成',
  WAITING: '等待中',
  FAILED: '失败',
  CANCELLED: '已取消',
  SKIPPED: '已跳过',
})[status]

export const processCallStatusLabel = (status: ProcessItemCallStatus): string => ({
  RUNNING: '执行中',
  COMPLETED: '完成',
  FAILED: '失败',
  REJECTED: '已驳回',
  CANCELLED: '已取消',
})[status]

/** 耗时：不足 1 秒写毫秒，否则写一位小数的秒。 */
export const formatElapsed = (ms: number): string => (ms < 1000 ? `${ms}ms` : `${(ms / 1000).toFixed(1)}s`)

/** 「失败：<说明>（<失败码>）」；缺说明或失败码时省略对应的部分。 */
export const failureText = (message: string | null | undefined, code: string | null | undefined): string => {
  const detail = message !== null && message !== undefined && message.trim() !== '' ? message.trim() : null
  if (detail !== null) return `失败：${detail}`
  const errorCode = code !== null && code !== undefined && code !== '' ? code : null
  if (errorCode !== null) return '失败，请稍后重试'
  return '失败'
}

/** 命中条数；服务端标记权威空结果时写「没有数据」，没有计数时为空串。 */
export const hitsText = (hits: number | null | undefined, empty: boolean | undefined): string => {
  if (empty === true) return '没有数据'
  if (hits !== null && hits !== undefined) return `${hits} 条`
  return ''
}

/** 调用结果：失败写原因，其余写状态词。 */
export const processCallResult = (call: ProcessItemCall): string => (
  call.status === 'FAILED' ? failureText(call.error_message, call.error_code) : processCallStatusLabel(call.status)
)

// 用户看得懂的工具名；不认识的名字原样显示，不在界面里猜。
const TOOL_LABELS: Readonly<Record<string, string>> = {
  query_records: '查询明细',
  aggregate: '统计',
  query_chart: '生成图表',
  get_timeline: '时间线',
  search_content: '搜索内容',
  get_rules: '口径规则',
  suggest_thresholds: '确认门槛',
  lookup_knowledge: '团队知识',
  today_focus: '今日关注',
  upsert_activity_draft: '更新跟进草稿',
  upsert_entity_draft: '准备资料草稿',
  discard_draft: '取消草稿',
  inspect_draft: '查看草稿',
}

export const processToolLabel = (tool: string): string => TOOL_LABELS[tool] ?? tool

const META_TONE_CLASS: Readonly<Record<NonNullable<ProcessItemMeta['tone']>, string>> = {
  danger: 'text-tone-danger',
  brand: 'text-brand',
  warning: 'text-tone-warning',
}

export const processMetaToneClass = (meta: ProcessItemMeta): string => (
  meta.tone === undefined ? 'text-muted-foreground' : META_TONE_CLASS[meta.tone]
)

/**
 * 步骤行元信息的优先级：失败 → 权限裁剪 → 结果截断 → 耗时（进行中是实时计时）→ 状态词。
 * 宿主为这一步给了元信息（实时阶段的耗时与评分）时以宿主为准。
 */
export const processItemMeta = (
  item: ProcessItem,
  hostMeta: ProcessItemMeta | undefined,
  liveElapsed: string | null
): ProcessItemMeta => {
  if (hostMeta !== undefined) return hostMeta
  const elapsed = item.elapsed_ms
  if (item.status === 'FAILED') {
    return { text: elapsed !== null && elapsed !== undefined ? `失败 · ${formatElapsed(elapsed)}` : '失败', tone: 'danger' }
  }
  const calls = item.calls ?? []
  if (calls.some((call) => call.scope_clipped === true)) return { text: '已裁剪', tone: 'warning' }
  if (item.clipped === true || calls.some((call) => call.truncated === true)) return { text: '已截断' }
  if (elapsed !== null && elapsed !== undefined) return { text: formatElapsed(elapsed) }
  if (item.status === 'RUNNING' && liveElapsed !== null) return { text: liveElapsed, tone: 'brand' }
  return { text: processStatusLabel(item.status) }
}
