<script setup lang="ts">
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'

export interface AssistantQuickQuestion {
  key: string
  label: string
  /** 会触发写入提名：点了照常先出确认卡。 */
  write: boolean
  /** send / cancel 点击即交由宿主处理；fill 只回填并聚焦输入框。cancel 与 send 的外观相同。 */
  kind: 'send' | 'fill' | 'cancel'
}

defineProps<{
  items: AssistantQuickQuestion[]
  disabled: boolean
}>()

const emit = defineEmits<{
  pick: [item: AssistantQuickQuestion]
}>()

const MAX_CHIPS = 3
</script>

<template>
  <div
    class="flex min-w-0 items-center gap-space-2 overflow-x-auto"
    role="group"
    aria-label="快捷提问"
    data-assistant-quick-questions
  >
    <span class="shrink-0 text-caption text-muted-foreground">试试</span>
    <TooltipProvider :delay-duration="250">
      <template v-for="item in items.slice(0, MAX_CHIPS)" :key="item.key">
        <Tooltip v-if="item.write">
          <TooltipTrigger as-child>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              class="shrink-0 rounded-full max-[767px]:min-h-touch-target"
              :disabled="disabled"
              @click="emit('pick', item)"
            >
              <span class="h-space-2 w-space-2 shrink-0 rounded-full bg-brand" aria-hidden="true" />
              {{ item.label }}
            </Button>
          </TooltipTrigger>
          <TooltipContent side="top">会先出确认卡</TooltipContent>
        </Tooltip>
        <Button
          v-else
          type="button"
          variant="secondary"
          size="sm"
          class="shrink-0 rounded-full max-[767px]:min-h-touch-target"
          :disabled="disabled"
          @click="emit('pick', item)"
        >
          {{ item.label }}
        </Button>
      </template>
    </TooltipProvider>
  </div>
</template>
