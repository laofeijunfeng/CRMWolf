/** DetailHero 事实行的单项；独立 .ts 以便类型感知工具解析（.vue 导出的类型对 eslint 不可见）。 */
export interface DetailHeroFact {
  text: string
  tone?: 'brand' | 'success' | 'warning' | 'danger' | 'info'
}
