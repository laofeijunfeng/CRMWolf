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
}>(), { embedded: false, elevated: false, card: false })

const emit = defineEmits<{
  'update:open': [value: boolean]
}>()
</script>

<template>
  <div v-if="embedded" class="flex flex-1 flex-col min-h-0 min-w-0 overflow-hidden" :class="card && 'rounded-lg bg-card'">
    <slot />
  </div>
  <Sheet v-else :open="open" @update:open="emit('update:open', $event)">
    <DetailSheetContent v-bind="elevated ? { elevated: true } : {}">
      <SheetTitle v-if="title" class="sr-only">{{ title }}</SheetTitle>
      <slot />
    </DetailSheetContent>
  </Sheet>
</template>
