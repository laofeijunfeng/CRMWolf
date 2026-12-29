<script setup lang="ts">
import { X } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'

defineProps<{
  label: string
}>()

const emit = defineEmits<{
  remove: []
}>()
</script>

<template>
  <div
    class="inline-flex min-w-0 max-w-full items-center gap-space-2 rounded-md border border-hairline bg-card pl-space-3 pr-space-1"
    data-assistant-context-indicator
  >
    <span class="h-space-2 w-space-2 shrink-0 rounded-full bg-brand" aria-hidden="true" />
    <TooltipProvider :delay-duration="250">
      <Tooltip>
        <TooltipTrigger as-child>
          <span class="min-w-0 truncate text-caption text-foreground">{{ label }}</span>
        </TooltipTrigger>
        <TooltipContent side="top">{{ label }}</TooltipContent>
      </Tooltip>
    </TooltipProvider>
    <Button
      type="button"
      variant="ghost"
      class="h-space-6 w-space-6 shrink-0 px-space-1 max-[767px]:h-touch-target max-[767px]:min-w-touch-target"
      aria-label="本次不带当前记录"
      @click="emit('remove')"
    >
      <X aria-hidden="true" />
    </Button>
  </div>
</template>
