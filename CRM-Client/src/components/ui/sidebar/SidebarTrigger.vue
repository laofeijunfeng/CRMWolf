<script setup lang="ts">
import type { HTMLAttributes } from "vue"
import { PanelLeft } from "lucide-vue-next"
import { cn } from "@/lib/utils"
import { Button } from '@/components/ui/button'
import { useSidebar } from "./utils"

const props = defineProps<{
  class?: HTMLAttributes["class"]
}>()

const { state, toggleSidebar } = useSidebar()
</script>

<template>
  <Button
    data-sidebar="trigger"
    variant="ghost"
    size="icon"
    :class="cn('size-7', props.class)"
    :title="state === 'collapsed' ? '展开侧边栏' : '收起侧边栏'"
    aria-label="切换侧边栏"
    @click="toggleSidebar"
  >
    <PanelLeft aria-hidden="true" />
  </Button>
</template>
