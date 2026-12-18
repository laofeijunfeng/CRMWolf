export type DetailInfoTone = 'brand' | 'success' | 'warning' | 'danger' | 'info'

export interface DetailInfoItem {
  key: string
  label: string
  value?: string | number | null | undefined
  sub?: string | null | undefined
  /** 值语气 */
  tone?: DetailInfoTone | undefined
  /** 次行语气 */
  subTone?: DetailInfoTone | undefined
  /** 0–100，渲染在次行前的进度条 */
  progress?: number | undefined
  /** 值悬停提示 */
  tooltip?: string | undefined
  cellTestId?: string | undefined
  /** 追加到格根（如 risk / 客户风险触发器类） */
  classes?: string | undefined
  valueClass?: string | undefined
  subClass?: string | undefined
}
