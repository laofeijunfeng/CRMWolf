<script setup lang="ts">
import type { HTMLAttributes } from 'vue'
import { ChevronDown } from 'lucide-vue-next'
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from '@/components/ui/collapsible'
import { cn } from '@/lib/utils'

interface Props {
  open: boolean
  title: string
  filledCount?: number | undefined
  unmountOnHide?: boolean
  triggerId?: string | undefined
  contentId?: string | undefined
  class?: HTMLAttributes['class'] | undefined
  contentClass?: HTMLAttributes['class'] | undefined
}

const props = withDefaults(defineProps<Props>(), {
  filledCount: undefined,
  triggerId: undefined,
  unmountOnHide: true,
  contentId: undefined,
  class: undefined,
  contentClass: undefined,
})

const emit = defineEmits<{
  'update:open': [value: boolean]
}>()
</script>

<template>
  <Collapsible
    :open="props.open"
    :unmount-on-hide="props.unmountOnHide"
    :class="cn('border-t border-border pt-3', props.class)"
    @update:open="emit('update:open', $event)"
  >
    <CollapsibleTrigger as-child>
      <button
        :id="props.triggerId"
        type="button"
        class="flex w-full items-center justify-between gap-3 rounded-md py-1.5 text-left transition-colors hover:bg-muted/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        :aria-expanded="props.open"
        :aria-controls="props.contentId"
      >
        <span class="flex min-w-0 items-center gap-2">
          <span class="text-body font-semibold text-foreground">{{ props.title }}</span>
          <span
            v-if="props.filledCount !== undefined"
            class="inline-flex items-center rounded-full bg-muted px-2 py-0.5 text-caption font-medium text-muted-foreground"
          >
            已填 {{ props.filledCount }} 项
          </span>
        </span>
        <span class="inline-flex shrink-0 items-center gap-1 text-caption font-medium text-muted-foreground">
          <span>{{ props.open ? '收起' : '展开' }}</span>
          <ChevronDown
            :class="cn('size-4 transition-transform duration-150', props.open && 'rotate-180')"
            aria-hidden="true"
          />
        </span>
      </button>
    </CollapsibleTrigger>
    <CollapsibleContent :id="props.contentId">
      <div :class="props.contentClass">
        <slot />
      </div>
    </CollapsibleContent>
  </Collapsible>
</template>
