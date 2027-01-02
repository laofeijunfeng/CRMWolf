<script setup lang="ts">
/**
 * DetailSheetCanvas - 详情抽屉的正文画布（抽屉里唯一的滚动区）
 *
 * 桌面：轻灰底（与列表页画布同一个 --background），白卡单列纵排、卡间距 12px。灰底画在滚动区本身，
 * 内容不足一屏也铺满；正文列由宿主提供，挂 `sheet-canvas__body` 取得桌面的间距与内边距。
 * 右栏里的清单、阅读抽屉、笔记编辑器不用它，仍是白纸。
 * < 768px：外壳已经是灰底，这里只剩滚动，各抽屉自己的移动端间距照旧。
 */
import { ScrollArea } from '@/components/ui/scroll-area'
import { cn } from '@/lib/utils'

interface Props {
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  class: undefined,
})
</script>

<template>
  <ScrollArea :class="cn('sheet-canvas flex-1', props.class)">
    <slot />
  </ScrollArea>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

@media (min-width: $bp-sm) {
  .sheet-canvas {
    min-height: 0;
    background: hsl(var(--background));

    // Reka 的内层包裹是 display: table，单行长文字会把整列撑宽；改回块级，长值才会在卡内换行
    :deep([data-reka-scroll-area-viewport] > div) {
      display: block !important;
    }
  }

  :slotted(.sheet-canvas__body) {
    gap: $space-3;
    padding: $space-4 $space-6 $space-6;
  }
}
</style>
