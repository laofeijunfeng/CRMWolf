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
export { default as DetailSheetAddMenu } from './DetailSheetAddMenu.vue'
export type { DetailSheetAddMenuItem } from './DetailSheetAddMenu.vue'
export { default as DetailSheetField } from './DetailSheetField.vue'
export { default as DetailSheetFieldGrid } from './DetailSheetFieldGrid.vue'
export { default as DetailSheetKpiBox } from './DetailSheetKpiBox.vue'
export { default as DetailSheetSkeleton } from './DetailSheetSkeleton.vue'
export {
  Sheet as DetailSheet,
  SheetDescription as DetailSheetDescription,
  SheetFooter as DetailSheetFooter,
  SheetHeader as DetailSheetHeader,
  SheetTitle as DetailSheetTitle,
} from '@/components/ui/sheet'

// ---------- 抽屉骨架：白色顶栏 → 轻灰画布 → 独立白卡 ----------
export { default as DetailSheetHead } from './DetailSheetHead.vue'
export { default as DetailSheetCanvas } from './DetailSheetCanvas.vue'
export { default as DetailHero } from './DetailHero.vue'
export type { DetailHeroFact } from './detailHero'
export { default as DetailInfoStrip } from './DetailInfoStrip.vue'
export type { DetailInfoItem, DetailInfoTone } from './detailInfo'
export { default as DetailSplitSheet } from './DetailSplitSheet.vue'
export { default as DetailSheetBar } from './DetailSheetBar.vue'
export { default as DetailFieldTable } from './DetailFieldTable.vue'
export { default as DetailRecordMeta } from './DetailRecordMeta.vue'
export { default as DetailSplitHeader } from './DetailSplitHeader.vue'
export { SPLIT_DRAWER_QUERY } from './detailSplit'
export type { DetailSplitMode, DetailSplitPathSegment } from './detailSplit'
export type { DetailTone } from './detailTone'
export { default as PaperList } from './PaperList.vue'
export type { PaperColumn } from './paperList'
export { default as DetailInfoCell } from './DetailInfoCell.vue'
export { default as DetailGroup } from './DetailGroup.vue'
export type { DetailGroupState } from './detailGroup'
export { default as DetailRowList } from './DetailRowList.vue'
export { default as DetailRecordRow } from './DetailRecordRow.vue'
export { default as DetailMoreBar } from './DetailMoreBar.vue'
export { default as DetailIconButton } from './DetailIconButton.vue'
export type { DetailRowAction, DetailRowActionRisk } from './detailRowActions'
export { default as StageSegments } from './StageSegments.vue'
export type { StageSegment } from './stageSegments'

export { default as ProgressDots } from './ProgressDots.vue'
export type { ProgressDotStep } from './progressDots'
export { default as SpecTable } from './SpecTable.vue'
export type { SpecTableItem } from './specTable'
