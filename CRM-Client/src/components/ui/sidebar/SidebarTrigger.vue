<script setup lang="ts">
import type { HTMLAttributes } from "vue"
import { PanelLeft } from "lucide-vue-next"
import { cn } from "@/lib/utils"
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { useSidebar } from "./utils"

const props = defineProps<{
  class?: HTMLAttributes["class"]
}>()

const { state, toggleSidebar } = useSidebar()
</script>

<template>
  <Tooltip>
    <TooltipTrigger as-child>
      <Button
        data-sidebar="trigger"
        variant="ghost"
        size="icon"
        :class="cn('size-7', props.class)"
        aria-label="切换侧边栏"
        @click="toggleSidebar"
      >
        <PanelLeft aria-hidden="true" />
      </Button>
    </TooltipTrigger>
    <TooltipContent>{{ state === 'collapsed' ? '展开侧边栏' : '收起侧边栏' }}</TooltipContent>
  </Tooltip>
</template>
