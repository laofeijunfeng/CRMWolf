/** SpecTable 的行描述；独立 .ts 以便类型感知工具解析（.vue 导出的类型对 eslint 不可见）。 */
export interface SpecTableItem {
  key?: string | undefined
  label: string
  value?: string | number | null | undefined
  mono?: boolean | undefined
  wide?: boolean | undefined
}
