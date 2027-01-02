<script setup lang="ts">
/**
 * DetailSheetContent - 统一的详情页 Sheet 组件
 *
 * 基于 MASTER.md §6.6 布局架构和 LAYOUT.md z-index 管理：
 * - 宽度：w-3/4 max-w-[1080px]（右侧 3/4，最大宽度 1080px）
 * - 移动端：全屏承载，使用动态视口高度并避开安全区域
 * - z-index：使用 SheetContent 默认 z-[201]（高于 Overlay z-[200]）
 * - 样式：外壳是纯白底、无边距（p-0）；正文的轻灰画布由 DetailSheetCanvas 画在滚动区上
 *
 * 规范依据：
 * - docs/LAYOUT.md - z-index 层级管理
 * - MASTER.md §3.5 - 组件封装原则（仅封装样式，保留原生动态效果）
 *
 * 使用场景：
 * - LeadDetailSheet（线索详情）
 * - OpportunityDetailSheet（商机详情）
 * - CustomerDetailSheet（客户详情）
 */
import { cn } from '@/lib/utils'
import { SheetContent } from '@/components/ui/sheet'

defineOptions({
  name: 'DetailSheetContent'
})

const props = withDefaults(defineProps<{
  elevated?: boolean
  /** v2 并排模式：外壳铺满左右留白，仍是一张纸（圆角 / 发丝边 / 阴影），两栏由 DetailSplitSheet 用发丝线分开 */
  split?: boolean | undefined
}>(), {
  elevated: false,
  split: false,
})
</script>

<template>
  <SheetContent
    side="right"
    :class="cn(
      'detail-sheet-content bg-card w-screen max-w-none sm:inset-y-3 sm:right-3 sm:h-[calc(100dvh-24px)] sm:w-3/4 sm:max-w-[1080px] sm:rounded-xl sm:border sm:border-hairline sm:shadow-3 sm:overflow-hidden p-0 gap-0 flex flex-col',
      props.split && 'sm:w-[calc(100%-24px)] sm:max-w-[100vw]',
    )"
    v-bind="elevated ? { elevated: true } : {}"
  >
    <slot />
  </SheetContent>
</template>

<style lang="scss">
@use '@/styles/tokens.scss' as *;

.detail-sheet-content {
  height: min(100vh, 100dvh);
  max-height: min(100vh, 100dvh);
  padding-left: env(safe-area-inset-left, 0px);
  padding-right: env(safe-area-inset-right, 0px);
  // 抽屉宽度就是容器查询的参照：SpecTable 字段网格（4 / 3 / 1 列）按抽屉实际宽度收列
  container-type: inline-size;
}

@media (max-width: $bp-sm - 1) {
  .detail-sheet-content {
    height: 100dvh;
    max-height: 100dvh;
    background: hsl(var(--background));
    padding-top: var(--safe-top);
    border-left: none;
    gap: 0;
    overflow-x: hidden;

    > [aria-label='关闭'] {
      top: calc(var(--safe-top) + 7px);
      right: 16px;
      width: 38px;
      height: 38px;
      min-width: 38px;
      min-height: 38px;
      z-index: 20;
      border-radius: 9999px;
      background: hsl(var(--card));
      border: 1px solid hsl(var(--border) / 0.72);
      box-shadow: var(--shadow-1);
      opacity: 1;
    }

    &:has(.detail-sheet-mobile-bar),
    &:has(.detail-context-header),
    &:has(.approval-source-header) {
      > [aria-label='关闭'] {
        display: none;
      }
    }
  }
}

@media (min-width: $bp-sm) {
  .detail-sheet-content {
    height: calc(100dvh - 24px);
    max-height: calc(100dvh - 24px);
    padding-left: 0;
    padding-right: 0;
  }
}
@media (min-width: $bp-sm) {
  // 单抽屉 ↔ 并排只动宽度：右边距固定，左边缘往左长到全宽 / 往右收回去。
  // - 之前并排模式同时改左右 inset：左边缘瞬间跳到 12px，右边缘被拽到中间再往右长，像右栏往右弹出去。
  // - max-width 一起过渡（单抽屉 1080px ↔ 并排 100vw）：不然关右栏时 max-width 立刻夹回 1080，宽度直接跳。
  .detail-sheet-content {
    right: $space-3;
    left: auto;
    transition:
      width var(--duration-overlay) var(--ease-standard),
      max-width var(--duration-overlay) var(--ease-standard);
  }
  // 抽屉自带关闭行（DetailSheetBar，并排宿主的目录抬头）：外壳的「×」不画，
  // 顶栏右上角那 64px 也不再预留——右上角整条留给关键数字 / 所属旅程
  .detail-sheet-content:has(.detail-sheet-bar) {
    > [aria-label='关闭'] {
      display: none;
    }

    .sheet-head {
      --sheet-head-end: #{$space-6};
    }
  }
}
</style>
