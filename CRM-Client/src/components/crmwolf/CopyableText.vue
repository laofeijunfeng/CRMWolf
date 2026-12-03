<script setup lang="ts">
import { Copy } from 'lucide-vue-next'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { copyToClipboard } from '@/utils/clipboard'

interface Props {
  /** 被复制并展示的值 */
  value: string
  /** 项名，用于提示「已复制<项名>」和无障碍名称 */
  label: string
  /** 是否使用等宽字体（编号、ID、URL 默认等宽） */
  mono?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  mono: true,
})

const handleClick = (): void => {
  void copyToClipboard(props.value, props.label)
}
</script>

<template>
  <Tooltip>
    <TooltipTrigger as-child>
      <button
        type="button"
        :class="[
          'copyable-text -mx-0.5 inline cursor-pointer rounded-sm px-0.5 text-left text-brand underline decoration-brand/40 decoration-dashed decoration-1 underline-offset-4 transition-colors [overflow-wrap:anywhere] hover:bg-wash-hover hover:decoration-brand active:bg-wash-hover',
          { 'font-mono': props.mono },
        ]"
        :aria-label="`复制${props.label} ${props.value}`"
        @click.stop="handleClick"
      >
        {{ props.value }}<Copy class="ml-1 inline-block size-3 shrink-0 align-[-0.125em] opacity-60" aria-hidden="true" />
      </button>
    </TooltipTrigger>
    <TooltipContent>点击复制{{ props.label }}</TooltipContent>
  </Tooltip>
</template>
