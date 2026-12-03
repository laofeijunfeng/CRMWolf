<script setup lang="ts">
import { BarChart3, Kanban, List } from 'lucide-vue-next'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'

export type ListDisplayModeOption = 'table' | 'board' | 'chart'

withDefaults(defineProps<{
  modelValue: string
  modes?: ListDisplayModeOption[]
  ariaLabel?: string
}>(), {
  modes: () => ['table', 'chart'],
  ariaLabel: '展示模式',
})

const emit = defineEmits<{
  'update:modelValue': [value: string]
}>()

const modeMeta: Record<ListDisplayModeOption, { label: string; icon: typeof List }> = {
  table: { label: '列表视图', icon: List },
  board: { label: '看板视图', icon: Kanban },
  chart: { label: '图表视图', icon: BarChart3 },
}
</script>

<template>
  <TooltipProvider :delay-duration="250">
    <Tabs
      :model-value="modelValue"
      class="w-auto shrink-0"
      @update:model-value="emit('update:modelValue', String($event))"
    >
      <TabsList
        :aria-label="ariaLabel"
        class="h-control gap-0 rounded-md bg-muted p-[calc((var(--control-h-md)-var(--control-h-sm))/2)]"
      >
        <Tooltip v-for="mode in modes" :key="mode">
          <TooltipTrigger as-child>
            <TabsTrigger
              :value="mode"
              :aria-label="modeMeta[mode].label"
              class="size-control-sm p-0 rounded-sm text-muted-foreground hover:text-foreground data-[state=active]:bg-card data-[state=active]:text-foreground data-[state=active]:shadow-1"
            >
              <component :is="modeMeta[mode].icon" class="size-icon-xs" aria-hidden="true" />
            </TabsTrigger>
          </TooltipTrigger>
          <TooltipContent>{{ modeMeta[mode].label }}</TooltipContent>
        </Tooltip>
      </TabsList>
    </Tabs>
  </TooltipProvider>
</template>
