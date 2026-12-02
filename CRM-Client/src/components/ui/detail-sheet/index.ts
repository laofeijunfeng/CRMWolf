/**
 * DetailSheet - 统一的详情页 Sheet 组件导出
 *
 * 规范依据：
 * - MASTER.md §3.5 - 组件封装原则
 * - docs/LAYOUT.md - z-index 层级管理
 */
export { default as DetailSheetContent } from './DetailSheetContent.vue'
export { default as DetailSheetSurface } from './DetailSheetSurface.vue'
export { default as MobileDetailBar } from './MobileDetailBar.vue'
export {
  Sheet as DetailSheet,
  SheetDescription as DetailSheetDescription,
  SheetFooter as DetailSheetFooter,
  SheetHeader as DetailSheetHeader,
  SheetTitle as DetailSheetTitle,
} from '@/components/ui/sheet'
