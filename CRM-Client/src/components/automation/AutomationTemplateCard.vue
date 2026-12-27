<script setup lang="ts">
import { ArrowRight, Clock, Sparkles } from 'lucide-vue-next'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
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
  <article
    class="flex flex-col justify-between gap-4 rounded-xl border border-border bg-card p-5 shadow-xs transition-colors hover:border-primary/40"
  >
    <div class="flex flex-col gap-3">
      <div class="flex items-start justify-between gap-3">
        <div class="flex items-center gap-2.5">
          <div class="flex size-9 shrink-0 items-center justify-center rounded-lg bg-secondary text-foreground">
            <Clock v-if="template.category === 'base'" class="size-4" aria-hidden="true" />
            <Sparkles v-else class="size-4" aria-hidden="true" />
          </div>
          <div>
            <h3 class="text-sm font-semibold text-foreground">{{ template.name }}</h3>
            <p class="mt-0.5 text-xs text-muted-foreground">{{ template.trigger_summary }}</p>
          </div>
        </div>
        <Badge variant="secondary" class="shrink-0">
          {{ template.category === 'base' ? '基础配置' : '推荐模板' }}
        </Badge>
      </div>

      <p class="text-sm leading-relaxed text-muted-foreground">
        {{ template.summary }}
      </p>

      <div class="rounded-lg bg-muted/50 px-3 py-2 text-xs text-muted-foreground">
        {{ template.action_summary }}
      </div>
    </div>

    <div class="flex justify-end pt-1">
      <Button
        size="sm"
        :disabled="disabled"
        @click="emit('select', template)"
      >
        使用此模板
        <ArrowRight class="ml-1.5 size-3.5" aria-hidden="true" />
      </Button>
    </div>
  </article>
</template>
