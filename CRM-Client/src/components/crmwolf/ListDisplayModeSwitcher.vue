<script setup lang="ts">
import { BarChart3, Kanban, List } from 'lucide-vue-next'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'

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
    <Tabs
      :model-value="modelValue"
      class="w-auto shrink-0"
      @update:model-value="emit('update:modelValue', String($event))"
    >
      <TabsList
        :aria-label="ariaLabel"
        class="display-mode-switcher__list gap-1.5 rounded-none bg-transparent p-0"
      >
        <Tooltip v-for="mode in modes" :key="mode">
          <TooltipTrigger as-child>
            <TabsTrigger
              :value="mode"
              :aria-label="modeMeta[mode].label"
              class="display-mode-switcher__trigger p-0 rounded-md border border-border bg-card text-muted-foreground shadow-1 transition-colors hover:bg-muted/60 hover:text-foreground data-[state=active]:border-foreground/20 data-[state=active]:bg-muted data-[state=active]:text-foreground data-[state=active]:shadow-none"
            >
              <component :is="modeMeta[mode].icon" class="size-icon-xs" aria-hidden="true" />
            </TabsTrigger>
          </TooltipTrigger>
          <TooltipContent>{{ modeMeta[mode].label }}</TooltipContent>
        </Tooltip>
      </TabsList>
    </Tabs>
</template>

<style scoped>
.display-mode-switcher__list {
  height: 32px;
}

.display-mode-switcher__trigger {
  width: 32px;
  height: 32px;
}
</style>
