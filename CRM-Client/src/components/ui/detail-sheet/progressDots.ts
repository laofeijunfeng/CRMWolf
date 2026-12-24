/** ProgressDots 的步骤描述；独立 .ts 以便类型感知工具解析（.vue 导出的类型对 eslint 不可见）。 */
export interface ProgressDotStep {
  key?: string | undefined
  label: string
  state?: 'done' | 'current' | 'todo' | 'rejected' | undefined
  /** 可点（采购阶段的下一步）：整步渲染成按钮，点它发 select */
  clickable?: boolean | undefined
  /** 名称下面的一行小字：谁 · 什么时候 · 理由（审批节点用它，阶段不传） */
  meta?: string | undefined
}
