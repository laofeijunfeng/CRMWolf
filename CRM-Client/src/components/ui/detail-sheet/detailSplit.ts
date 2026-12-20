/** 并排抽屉的共享常量与类型；独立 .ts 以便类型感知工具解析（.vue 导出的类型对 eslint 不可见）。 */
/** v2 并排抽屉只在足够宽的视口出现（Q9=A：1280 及以上）；更窄沿用整屏替换。 */
export const SPLIT_DRAWER_QUERY = '(min-width: 1280px)'

export interface DetailSplitPathSegment {
  label: string
  /** 上级段可点；最后一段是当前段 */
  clickable?: boolean | undefined
}

export type DetailSplitMode = 'single' | 'split' | 'replace'
