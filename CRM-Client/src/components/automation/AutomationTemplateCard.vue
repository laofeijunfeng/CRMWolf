<script setup lang="ts">
import { ArrowRight, Clock, Sparkles } from 'lucide-vue-next'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import type { AutomationTemplate } from '@/schemas/automation'

interface Props {
  template: AutomationTemplate
  disabled?: boolean
}

withDefaults(defineProps<Props>(), {
  disabled: false,
})

const emit = defineEmits<{
  select: [template: AutomationTemplate]
}>()
</script>

<template>
  <Card class="flex flex-col justify-between gap-space-4 p-space-4 transition-colors hover:border-brand/40">
    <div class="flex flex-col gap-space-3">
      <div class="flex items-start justify-between gap-space-3">
        <div class="flex items-center gap-space-3">
          <div class="flex size-9 shrink-0 items-center justify-center rounded-lg bg-surface-inset text-muted-foreground">
            <Clock v-if="template.category === 'base'" class="size-4" aria-hidden="true" />
            <Sparkles v-else class="size-4" aria-hidden="true" />
          </div>
          <div>
            <h3 class="text-body-strong text-foreground">{{ template.name }}</h3>
            <p class="mt-space-1 text-caption text-muted-foreground">{{ template.trigger_summary }}</p>
          </div>
        </div>
        <Badge variant="secondary" class="shrink-0 font-medium">
          {{ template.category === 'base' ? '基础配置' : '推荐模板' }}
        </Badge>
      </div>

      <p class="text-body leading-relaxed text-muted-foreground">
        {{ template.summary }}
      </p>

      <div class="rounded-md bg-muted/50 px-space-3 py-space-2 text-caption text-muted-foreground">
        {{ template.action_summary }}
      </div>
    </div>

    <div class="flex justify-end pt-space-1">
      <Button
        type="button"
        variant="outline"
        size="sm"
        :disabled="disabled"
        @click="emit('select', template)"
      >
        使用此模板
        <ArrowRight class="size-3.5" aria-hidden="true" />
      </Button>
    </div>
  </Card>
</template>
