/**
 * DetailRowList 的本地行操作结构类型。
 *
 * ui 层不能引用 crmwolf/tableRowActionTypes.ts（层级方向），因此这里定义结构性契约，
 * crmwolf 的 ActionConfig 因结构兼容而可直接传入。
 */
import type { Component } from 'vue'

export type DetailRowActionRisk = 'normal' | 'state-transition' | 'destructive' | 'approval'

export interface DetailRowAction {
  label: string
  handler: (row: Record<string, unknown>) => void
  id?: string
  visible?: boolean
  disabled?: boolean
  disabledReason?: string | undefined
  icon?: Component
  destructive?: boolean
  separator?: boolean
  risk?: DetailRowActionRisk
}

/** 菜单项无障碍名称：禁用时把原因并入文案，读屏与视觉一致。 */
export function getDetailRowActionLabel(action: DetailRowAction): string {
  const reason = action.disabled === true ? (action.disabledReason?.trim() ?? '') : ''
  return reason === '' ? action.label : `${action.label}（${reason}）`
}
