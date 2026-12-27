<script setup lang="ts">
import { computed } from 'vue'
import { CornerDownLeft, Sparkles } from 'lucide-vue-next'
import type { ActivitySearchItem } from '@/schemas/globalSearch'
import { splitTextByTerms } from './highlightText'

const props = defineProps<{
  item: ActivitySearchItem
  active: boolean
  compact?: boolean
}>()

const emit = defineEmits<{
  select: []
  hover: []
}>()

const snippetChunks = computed(() => splitTextByTerms(props.item.snippet, props.item.highlight_terms))

const occurredDate = computed(() => {
  const raw = props.item.occurred_at
  if (!raw) return ''
  return raw.slice(0, 10)
})
</script>

<template>
  <button
    type="button"
    role="option"
    :aria-selected="active"
    class="gs-activity-row flex w-full flex-col gap-space-2 rounded-lg px-space-3 py-space-3 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    :class="[
      active ? 'bg-brand/10' : 'hover:bg-accent/50',
      compact ? 'gs-activity-row--compact' : '',
    ]"
    @click="emit('select')"
    @mouseenter="emit('hover')"
  >
    <div class="flex w-full items-center justify-between gap-space-2">
      <div class="flex min-w-0 items-center gap-space-2">
        <span
          class="gs-activity-monogram tone-surface flex shrink-0 items-center justify-center rounded-sm font-semibold select-none"
          data-tone="brand"
          aria-hidden="true"
        >
          {{ item.customer_monogram }}
        </span>
        <span class="truncate text-body font-medium text-foreground">
          {{ item.customer_name }}
        </span>
        <span
          class="tone-surface inline-flex shrink-0 items-center rounded-sm px-space-2 py-0.5 text-caption font-medium"
          :data-tone="item.is_meeting ? 'info' : 'neutral'"
        >
          {{ item.activity_kind_label }}
        </span>
        <span
          v-if="item.match_source === 'semantic'"
          class="tone-surface inline-flex shrink-0 items-center gap-1 rounded-sm px-space-2 py-0.5 text-caption font-medium"
          data-tone="brand"
        >
          <Sparkles class="size-3" aria-hidden="true" />
          语义相近
        </span>
      </div>

      <div class="flex shrink-0 items-center gap-space-2 text-caption text-muted-foreground tabular-nums">
        <span>
          {{ occurredDate }}<template v-if="item.author_name"> · {{ item.author_name }}</template>
        </span>
        <CornerDownLeft
          v-if="active && !compact"
          class="hidden size-3.5 text-brand sm:block"
          aria-hidden="true"
        />
      </div>
    </div>

    <p class="gs-activity-snippet line-clamp-2 text-control-sm text-muted-foreground">
      <template v-for="(chunk, idx) in snippetChunks" :key="idx">
        <mark v-if="chunk.highlighted" class="gs-mark">{{ chunk.text }}</mark>
        <template v-else>{{ chunk.text }}</template>
      </template>
    </p>
  </button>
</template>

<style scoped lang="scss">
.gs-activity-row {
  transition: background-color var(--duration-fast) var(--ease-standard);
}

.gs-activity-row--compact {
  background-color: hsl(var(--card));
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius-lg);
}

.gs-activity-monogram {
  width: 24px;
  height: 24px;
  font-size: var(--font-size-caption);
}

.gs-activity-snippet {
  margin: 0;
  line-height: var(--line-height-body);
}

.gs-mark {
  background-color: color-mix(in srgb, hsl(var(--brand)) 16%, transparent);
  color: hsl(var(--brand));
  font-weight: 600;
  border-radius: 3px;
  padding: 0 2px;
}
</style>
