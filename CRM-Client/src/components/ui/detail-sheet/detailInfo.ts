import type { DetailTone } from './detailTone'

/** 与状态徽标同一套语气，可以直接传状态的 tone；neutral 就是默认字色 */
export type DetailInfoTone = DetailTone

export interface DetailInfoItem {
  key: string
  label: string
  value?: string | number | null | undefined
  sub?: string | null | undefined
  /** 值语气 */
  tone?: DetailInfoTone | undefined
  /** 次行语气 */
  subTone?: DetailInfoTone | undefined
  /** 值悬停提示 */
  tooltip?: string | undefined
  cellTestId?: string | undefined
  /** 追加到格根（如 risk / 客户风险触发器类） */
  classes?: string | undefined
  valueClass?: string | undefined
  subClass?: string | undefined
}
