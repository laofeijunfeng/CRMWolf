<script setup lang="ts">
/**
 * DetailSheetContent - 统一的详情页 Sheet 组件
 *
 * 基于 MASTER.md §6.6 布局架构和 LAYOUT.md z-index 管理：
 * - 宽度：w-3/4 max-w-[1080px]（右侧 3/4，最大宽度 1080px）
 * - 移动端：全屏承载，使用动态视口高度并避开安全区域
 * - z-index：使用 SheetContent 默认 z-[201]（高于 Overlay z-[200]）
 * - 样式：统一白色背景、无边距（p-0）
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
  /** v2 并排模式：外壳变透明容器铺满左右留白，两张卡由 DetailSplitSheet 画 */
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
      props.split && 'detail-sheet-content--split sm:inset-x-3 sm:w-[calc(100%-24px)] sm:max-w-none sm:bg-transparent sm:border-0 sm:rounded-none sm:shadow-none',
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
  .detail-sheet-content {
    transition: width var(--duration-overlay) var(--ease-standard);
  }

  .detail-sheet-content--split {
    > [aria-label='关闭'] {
      display: none;
    }
  }
}
</style>
