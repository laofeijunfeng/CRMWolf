<script setup lang="ts">
/**
 * AskAssistantButton - 「问助手」：带着当前对象进销售助手
 *
 * 抽屉级动作，放在关闭行（DetailSheetBar / 焦点抬头）行尾，由宿主接 click 决定带什么上下文；
 * 手机端沿用移动顶栏里的图标钮，不用这个按钮。
 */
import { Sparkles } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'

defineEmits<{
  click: []
}>()
</script>

<template>
  <Button
    type="button"
    variant="outline"
    size="sm"
    data-ask-assistant
    @click="$emit('click')"
  >
    <Sparkles aria-hidden="true" />
    问助手
  </Button>
</template>
