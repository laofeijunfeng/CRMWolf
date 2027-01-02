<script setup lang="ts">
/**
 * ClampedText - 长文字默认只露两行，真放不下才出现「展开全文 / 收起」
 *
 * 字号、字重跟着外层；换行照原文保留。记录行里的长内容（如线索跟进）用它，不让一条记录撑高整张卡。
 */
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Button } from '@/components/ui/button'

interface Props {
  text: string
}

const props = defineProps<Props>()

const bodyRef = ref<HTMLElement | null>(null)
const expanded = ref(false)
const overflowing = ref(false)
let resizeObserver: ResizeObserver | undefined

const measure = (): void => {
  const body = bodyRef.value
  // 展开时两行的限制不在，量不出来；保留上一次的结果，「收起」才不会消失
  if (body === null || expanded.value) return
  overflowing.value = body.scrollHeight > body.clientHeight + 1
}

onMounted(() => {
  measure()
  if (typeof ResizeObserver === 'undefined' || bodyRef.value === null) return
  resizeObserver = new ResizeObserver(measure)
  resizeObserver.observe(bodyRef.value)
})

onBeforeUnmount(() => resizeObserver?.disconnect())

watch(() => props.text, () => {
  expanded.value = false
  void nextTick(measure)
})
</script>

<template>
  <div class="flex min-w-0 flex-col items-start gap-space-1">
    <p
      ref="bodyRef"
      class="m-0 whitespace-pre-wrap break-words [overflow-wrap:anywhere]"
      :class="{ 'line-clamp-2': !expanded }"
    >
      {{ text }}
    </p>
    <Button
      v-if="overflowing"
      type="button"
      variant="link"
      size="sm"
      class="h-auto p-0"
      :aria-expanded="expanded"
      @click="expanded = !expanded"
    >
      {{ expanded ? '收起' : '展开全文' }}
    </Button>
  </div>
</template>
