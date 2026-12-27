<script setup lang="ts">
import { computed } from 'vue'
import { Sparkles } from 'lucide-vue-next'
import type { ActivitySearchItem } from '@/schemas/globalSearch'
import { splitTextByTerms } from './highlightText'

const props = defineProps<{
  item: ActivitySearchItem
}>()

const emit = defineEmits<{
  select: []
}>()

const snippetChunks = computed(() => splitTextByTerms(props.item.snippet, props.item.highlight_terms))
const occurredDate = computed(() => (props.item.occurred_at ? props.item.occurred_at.slice(0, 10) : ''))
</script>

<template>
  <button
    type="button"
    role="option"
    aria-selected="false"
    class="gs-m-activity-card flex w-full flex-col gap-space-2 p-space-3 text-left"
    @click="emit('select')"
  >
    <div class="flex w-full items-center justify-between gap-space-2">
      <div class="flex min-w-0 items-center gap-space-2">
        <span
          class="gs-m-activity-card__monogram tone-surface flex shrink-0 items-center justify-center rounded-sm font-semibold select-none"
          data-tone="brand"
          aria-hidden="true"
        >
          {{ item.customer_monogram }}
        </span>
        <span class="truncate text-body font-semibold text-foreground">
          {{ item.customer_name }}
        </span>
        <span
          class="tone-surface inline-flex shrink-0 items-center rounded-sm px-space-1 py-0.5 text-caption font-medium"
          :data-tone="item.is_meeting ? 'info' : 'neutral'"
        >
          {{ item.activity_kind_label }}
        </span>
        <span
          v-if="item.match_source === 'semantic'"
          class="tone-surface inline-flex shrink-0 items-center gap-0.5 rounded-sm px-space-1 py-0.5 text-caption font-medium"
          data-tone="brand"
        >
          <Sparkles class="size-3" aria-hidden="true" />
          语义相近
        </span>
      </div>

      <span class="shrink-0 text-caption text-muted-foreground tabular-nums">
        {{ occurredDate }}
      </span>
    </div>

    <p class="gs-m-activity-card__snippet line-clamp-2 text-control-sm text-muted-foreground">
      <template v-for="(chunk, idx) in snippetChunks" :key="idx">
        <mark v-if="chunk.highlighted" class="gs-m-mark">{{ chunk.text }}</mark>
        <template v-else>{{ chunk.text }}</template>
      </template>
    </p>
  </button>
</template>

<style scoped lang="scss">
.gs-m-activity-card {
  border-radius: var(--mobile-panel-radius, var(--radius-lg));
  border: 1px solid var(--hairline);
  background: hsl(var(--card));
  box-shadow: var(--mobile-card-shadow, var(--shadow-1));
  touch-action: manipulation;
  user-select: none;
  -webkit-tap-highlight-color: transparent;
  transition:
    transform var(--duration-base) var(--ease-standard),
    background-color var(--duration-base) var(--ease-standard);

  &:active {
    transform: scale(var(--press-scale));
    background: hsl(var(--accent));
  }
}

.gs-m-activity-card__monogram {
  width: 24px;
  height: 24px;
  font-size: var(--font-size-caption);
}

.gs-m-activity-card__snippet {
  margin: 0;
  line-height: var(--line-height-body);
}

.gs-m-mark {
  background-color: color-mix(in srgb, hsl(var(--brand)) 16%, transparent);
  color: hsl(var(--brand));
  font-weight: 600;
  border-radius: 3px;
  padding: 0 2px;
}
</style>
