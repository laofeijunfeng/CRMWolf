import { formatLocalDate } from '@/utils/format'

/**
 * 数据看板图表唯一语义色板（仅使用 base.css 语义图表令牌，禁止使用 danger 红作为常规序列色）。
 */
export const DASHBOARD_CHART_PALETTE: readonly string[] = [
  'hsl(var(--chart-1))',
  'hsl(var(--chart-2))',
  'hsl(var(--chart-3))',
  'hsl(var(--chart-4))',
  'hsl(var(--chart-5))',
]

export function getDashboardSeriesColor(index: number): string {
  return DASHBOARD_CHART_PALETTE[index % DASHBOARD_CHART_PALETTE.length] ?? 'hsl(var(--chart-1))'
}

/**
 * 将 `YYYY-MM-DD` 字符串安全解析为本地时区 Date，避免 `new Date('YYYY-MM-DD')` 按 UTC 偏移一天。
 */
export function parseLocalDate(raw: string | null | undefined): Date | null {
  if (raw === null || raw === undefined) return null
  const trimmed = raw.trim()
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(trimmed)
  if (match === null) return null
  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  const date = new Date(year, month - 1, day)
  if (
    Number.isNaN(date.getTime()) ||
    date.getFullYear() !== year ||
    date.getMonth() !== month - 1 ||
    date.getDate() !== day
  ) {
    return null
  }
  return date
}

export function serializeLocalDate(date: Date | null | undefined): string | null {
  if (date === null || date === undefined || Number.isNaN(date.getTime())) return null
  return formatLocalDate(date)
}
