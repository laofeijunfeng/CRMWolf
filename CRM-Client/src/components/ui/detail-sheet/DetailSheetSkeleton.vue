<script setup lang="ts">
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'

interface Props {
  cards?: number | undefined
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  cards: 2,
  class: undefined,
})
</script>

<template>
  <div :class="cn('flex flex-col gap-space-6', props.class)" role="status" aria-label="加载中">
    <div
      v-for="cardIndex in cards"
      :key="cardIndex"
      class="overflow-hidden rounded-lg border border-hairline bg-card shadow-1"
    >
      <div class="border-b border-border px-space-4 py-space-3">
        <Skeleton class="h-4 w-28" />
      </div>
      <div class="grid grid-cols-2 gap-x-space-4 gap-y-[14px] p-space-4 md:grid-cols-4">
        <div v-for="fieldIndex in 4" :key="fieldIndex" class="flex flex-col gap-space-2">
          <Skeleton class="h-3 w-16" />
          <Skeleton class="h-4 w-full max-w-[140px]" />
        </div>
      </div>
    </div>
  </div>
</template>
