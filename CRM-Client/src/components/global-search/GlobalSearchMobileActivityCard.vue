<script setup lang="ts">
import { computed } from 'vue'
import { Sparkles } from 'lucide-vue-next'
import { MobileMonogram, PersonAvatar } from '@/components/crmwolf'
import type { ActivitySearchItem } from '@/schemas/globalSearch'
import GlobalSearchHighlight from './GlobalSearchHighlight.vue'

const props = defineProps<{
  item: ActivitySearchItem
}>()

const emit = defineEmits<{
  select: []
}>()

const occurredDate = computed(() => (props.item.occurred_at ? props.item.occurred_at.slice(0, 10) : ''))
</script>

<template>
  <button
    type="button"
    role="option"
    aria-selected="false"
    class="gs-m-activity-card flex w-full items-start gap-space-3 p-space-3 text-left"
    @click="emit('select')"
  >
    <MobileMonogram :name="item.customer_name" tone="neutral" />

    <div class="min-w-0 flex-1 space-y-space-1">
      <div class="flex items-center justify-between gap-space-2">
        <div class="flex min-w-0 items-center gap-space-1">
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
            class="tone-surface inline-flex shrink-0 items-center gap-space-1 rounded-sm px-space-1 py-0.5 text-caption font-medium"
            data-tone="brand"
          >
            <Sparkles class="size-icon-xs" aria-hidden="true" />
            语义相近
          </span>
        </div>

        <span class="shrink-0 text-caption text-muted-foreground tabular-nums">
          {{ occurredDate }}
        </span>
      </div>

      <p class="gs-m-activity-card__snippet line-clamp-2 text-body text-muted-foreground">
        <GlobalSearchHighlight :text="item.snippet" :terms="item.highlight_terms" />
      </p>

      <div v-if="item.author_name" class="pt-space-1">
        <PersonAvatar :name="item.author_name" size="xs" />
      </div>
    </div>
  </button>
</template>

<style scoped lang="scss">
.gs-m-activity-card {
  border-radius: var(--mobile-card-radius, var(--radius-xl));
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
    background: var(--wash-hover);
  }
}

.gs-m-activity-card__snippet {
  margin: 0;
  line-height: var(--line-height-body);
}
</style>
