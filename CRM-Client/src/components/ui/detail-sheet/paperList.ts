/** PaperList 的列描述；独立 .ts 以便类型感知工具解析。 */
export interface PaperColumn {
  key: string
  label: string
  /** CSS grid 轨道，如 '32px'、'minmax(0,1.2fr)'、'auto' */
  width: string
}
