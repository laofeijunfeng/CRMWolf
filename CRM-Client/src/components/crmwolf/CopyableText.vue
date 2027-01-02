<script setup lang="ts">
import type { Component } from 'vue'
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
  /** inline = 行内虚线文字（默认）；chip = 描边小胶囊 + 复制图标，用在详情抽屉的编号、电话、税号 */
  variant?: 'inline' | 'chip'
  /** chip：值前面的图标 */
  icon?: Component | undefined
  /** chip：值前面的说明字，如「税号」 */
  prefix?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  mono: true,
  variant: 'inline',
  icon: undefined,
  prefix: undefined,
})

const handleClick = (): void => {
  void copyToClipboard(props.value, props.label)
}
</script>

<template>
  <Tooltip>
    <TooltipTrigger as-child>
      <button
        v-if="variant === 'chip'"
        type="button"
        class="copyable-text inline-flex max-w-full cursor-pointer items-center gap-1 rounded-sm border border-hairline bg-surface-inset px-2 py-0.5 text-left text-control-sm text-foreground transition-colors hover:bg-wash-hover [&_svg]:size-icon-xs [&_svg]:shrink-0 [&_svg]:text-muted-foreground"
        :aria-label="`复制${props.label} ${props.value}`"
        @click.stop="handleClick"
      >
        <component :is="props.icon" v-if="props.icon" aria-hidden="true" />
        <span v-if="props.prefix" class="shrink-0 text-muted-foreground">{{ props.prefix }}</span>
        <span :class="['min-w-0 [overflow-wrap:anywhere]', { 'font-mono': props.mono }]">{{ props.value }}</span>
        <Copy aria-hidden="true" />
      </button>
      <button
        v-else
        type="button"
        :class="[
          'copyable-text -mx-0.5 inline cursor-pointer rounded-sm px-0.5 text-left text-brand underline decoration-brand/40 decoration-dashed decoration-1 underline-offset-4 transition-colors [overflow-wrap:anywhere] hover:bg-wash-hover hover:decoration-brand active:bg-wash-hover',
          { 'font-mono': props.mono },
        ]"
        :aria-label="`复制${props.label} ${props.value}`"
        @click.stop="handleClick"
      >
        {{ props.value }}
      </button>
    </TooltipTrigger>
    <TooltipContent>点击复制{{ props.label }}</TooltipContent>
  </Tooltip>
</template>
