<script setup lang="ts">
/** Deal-journey milestone card in the customer timeline; read-only, no expansion. */
import { computed } from 'vue'
import type { CustomerTimelineJourneyEventItem } from '@/schemas/customerTimeline'
import { getText } from '@/utils/activityPrimaryContent'
import {
  JOURNEY_EVENT_LABELS,
  JOURNEY_EVENT_PILL_TONES,
  formatTimelineTime,
  getJourneyColorVar
} from '@/utils/customerTimeline'
import CustomerTimelinePill from './CustomerTimelinePill.vue'

const props = defineProps<{
  item: CustomerTimelineJourneyEventItem
}>()

const emit = defineEmits<{
  'view-journey': [journeyPublicId: string]
}>()

const label = computed(() => JOURNEY_EVENT_LABELS[props.item.event_type] ?? props.item.event_type)
const summary = computed(() => getText(props.item.summary))
const operator = computed(() => getText(props.item.operator_name))
</script>

<template>
  <article class="timeline-journey-card" data-testid="timeline-journey-event">
    <div class="timeline-journey-card__row">
      <CustomerTimelinePill :label="label" :tone="JOURNEY_EVENT_PILL_TONES[item.event_type] ?? 'neutral'" />
      <span class="timeline-journey-card__summary">{{ summary !== '' ? summary : label }}</span>
      <time class="timeline-journey-card__time" :datetime="item.occurred_at">{{ formatTimelineTime(item.occurred_at) }}</time>
    </div>
    <div class="timeline-journey-card__meta">
      <CustomerTimelinePill
        :label="item.journey.name"
        :dot-color="getJourneyColorVar(item.journey.public_id)"
        :interactive="item.journey.status !== 'ARCHIVED'"
        @click="emit('view-journey', item.journey.public_id)"
      />
      <span v-if="operator !== ''" class="timeline-journey-card__operator">{{ operator }}</span>
    </div>
  </article>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.timeline-journey-card {
  display: grid;
  gap: $space-2;
  padding: $space-3;
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius-lg);
  background: hsl(var(--card));
}

.timeline-journey-card__row,
.timeline-journey-card__meta {
  display: flex;
  align-items: center;
  gap: $space-2;
  min-width: 0;
}

.timeline-journey-card__summary {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  color: hsl(var(--foreground));
  font-size: var(--font-size-body);
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.timeline-journey-card__time {
  flex-shrink: 0;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  font-variant-numeric: tabular-nums;
}

.timeline-journey-card__operator {
  min-width: 0;
  overflow: hidden;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  text-overflow: ellipsis;
  white-space: nowrap;

  &::before {
    content: '·';
    margin-right: $space-2;
  }
}

@media (max-width: $bp-sm - 1) {
  .timeline-journey-card__row {
    flex-wrap: wrap;
    row-gap: $space-1;
  }

  .timeline-journey-card__summary {
    order: 1;
    flex-basis: 100%;
  }

  .timeline-journey-card__time {
    margin-left: auto;
  }
}
</style>
