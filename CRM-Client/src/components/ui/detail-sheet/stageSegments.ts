/** 采购阶段的一段：走过 / 当前 / 没到；可点的是下一步 */
export interface StageSegment {
  key?: string | number | undefined
  label: string
  /** 阶段赢率，写在名称后面，如「80%」 */
  percent?: string | undefined
  state: 'done' | 'current' | 'todo'
  clickable?: boolean | undefined
}
