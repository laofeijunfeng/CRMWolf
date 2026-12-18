<script setup lang="ts">
import { Info } from 'lucide-vue-next'
import AgentUIBanner from '@/components/agent-ui/AgentUIBanner.vue'
import { Button } from '@/components/ui/button'

defineProps<{
  text: string
}>()

const emit = defineEmits<{
  go: []
}>()
</script>

<template>
  <AgentUIBanner
    tone="info"
    role="status"
    :icon="Info"
    :title="text"
    data-assistant-waiting-hint
  >
    <template #actions>
      <Button
        type="button"
        variant="outline"
        size="sm"
        class="max-[767px]:min-h-touch-target"
        @click="emit('go')"
      >去确认</Button>
    </template>
  </AgentUIBanner>
</template>
