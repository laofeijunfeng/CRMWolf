<script setup lang="ts">
import { Sheet, SheetTitle } from '@/components/ui/sheet'
import { DetailSheetContent } from '@/components/ui/detail-sheet'

withDefaults(defineProps<{
  open: boolean
  embedded?: boolean | undefined
  elevated?: boolean | undefined
  /** 内嵌时作为一张纸面卡（bg-card + radius-lg）；配合面板铺满场景 */
  card?: boolean | undefined
  /** 抽屉无障碍名称；内容未自带 DetailSheetTitle 时必须提供（内容可内嵌，不能依赖 Dialog 上下文） */
  title?: string | undefined
  /** v2 并排模式（透传给 DetailSheetContent） */
  split?: boolean | undefined
}>(), { embedded: false, elevated: false, card: false, split: false })

const emit = defineEmits<{
  'update:open': [value: boolean]
  /** Reka DialogContent 的 Esc 钩子：调用方可在并排 / 下钻时先退一级并 preventDefault() */
  'escape-key-down': [event: KeyboardEvent]
}>()
</script>

<template>
  <div v-if="embedded" class="detail-sheet-surface--embedded flex flex-1 flex-col min-h-0 min-w-0 overflow-hidden" :class="card && 'rounded-lg bg-card'">
    <slot />
  </div>
  <Sheet v-else :open="open" @update:open="emit('update:open', $event)">
    <DetailSheetContent
      v-bind="elevated ? { elevated: true } : {}"
      :split="split"
      @escape-key-down="emit('escape-key-down', $event)"
    >
      <SheetTitle v-if="title" class="sr-only">{{ title }}</SheetTitle>
      <slot />
    </DetailSheetContent>
  </Sheet>
</template>

<style scoped lang="scss">
// 内嵌面板的宽度就是容器查询的参照（SpecTable 字段网格按它收列）
.detail-sheet-surface--embedded {
  container-type: inline-size;
}
</style>
