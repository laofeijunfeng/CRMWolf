<script setup lang="ts">
/**
 * DetailIconButton - 记录行尾的图标按钮（编辑、删除、设为默认、复制……）
 *
 * 28px 白底描边方钮，常显。`label` 写全是谁的什么（「删除联系人 张启明」）给读屏，悬停只提示短的 `tip`（「删除」）。
 * 带文字的行内动作（登记回款、下载发票）直接用 Button size="sm"，不走这里。
 */
import type { Component } from 'vue'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'

defineOptions({ inheritAttrs: false })

interface Props {
  icon: Component
  label: string
  tip: string
  disabled?: boolean
  loading?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  disabled: false,
  loading: false,
})

const emit = defineEmits<{
  click: [event: MouseEvent]
}>()
</script>

<template>
  <Tooltip>
    <TooltipTrigger as-child>
      <Button
        v-bind="$attrs"
        type="button"
        variant="outline"
        size="icon-sm"
        class="bg-card"
        :aria-label="props.label"
        :disabled="props.disabled"
        :loading="props.loading"
        @click="emit('click', $event)"
      >
        <component :is="props.icon" aria-hidden="true" />
      </Button>
    </TooltipTrigger>
    <TooltipContent>{{ props.tip }}</TooltipContent>
  </Tooltip>
</template>
