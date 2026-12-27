<script setup lang="ts">
/** Deal-journey milestone in the customer timeline: a borderless axis row; read-only, no expansion. */
import { computed } from 'vue'
import type { CustomerTimelineJourneyEventItem } from '@/schemas/customerTimeline'
import { getText } from '@/utils/activityPrimaryContent'
import {
  JOURNEY_EVENT_LABELS,
  JOURNEY_EVENT_PILL_TONES,
  formatTimelineTime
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
  <article class="timeline-journey-row" data-testid="timeline-journey-event">
    <div class="timeline-journey-row__head">
      <CustomerTimelinePill class="timeline-journey-row__type" :label="label" :tone="JOURNEY_EVENT_PILL_TONES[item.event_type] ?? 'neutral'" />
      <span class="timeline-journey-row__summary">{{ summary !== '' ? summary : label }}</span>
      <time class="timeline-journey-row__time" :datetime="item.occurred_at">{{ formatTimelineTime(item.occurred_at) }}</time>
    </div>
    <div class="timeline-journey-row__meta">
      <CustomerTimelinePill
        class="timeline-journey-row__journey"
        :label="item.journey.name"
        capsule
        :interactive="item.journey.status !== 'ARCHIVED'"
        @click="emit('view-journey', item.journey.public_id)"
      />
      <button
        type="button"
        class="timeline-journey-row__link"
        :disabled="item.journey.status === 'ARCHIVED'"
        @click="emit('view-journey', item.journey.public_id)"
      >
        {{ item.journey.name }} ›
      </button>
      <span v-if="operator !== ''" class="timeline-journey-row__operator">{{ operator }}</span>
    </div>
  </article>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

// Block padding keeps the first line level with the axis node, like the bordered activity cards.
.timeline-journey-row {
  display: grid;
  gap: $space-1;
  padding: $space-3 0;
}

.timeline-journey-row__head,
.timeline-journey-row__meta {
  display: flex;
  align-items: center;
  gap: $space-2;
  min-width: 0;
}

.timeline-journey-row__summary {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  color: hsl(var(--foreground));
  font-size: var(--font-size-body);
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.timeline-journey-row__time {
  flex-shrink: 0;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  font-variant-numeric: tabular-nums;
}

.timeline-journey-row__operator {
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
  .timeline-journey-row__head {
    flex-wrap: wrap;
    row-gap: $space-1;
  }

  .timeline-journey-row__summary {
    order: 1;
    flex-basis: 100%;
  }

  .timeline-journey-row__time {
    margin-left: auto;
  }
}

// 桌面：纸面行（宿主的行画带子和发丝线），没有胶囊；旅程名是文字链接
@media (min-width: $bp-sm) {
  .timeline-journey-row {
    padding: 0;
  }

  .timeline-journey-row__type,
  .timeline-journey-row__journey {
    display: none;
  }

  .timeline-journey-row__summary {
    font-weight: 500;
    white-space: normal;
    overflow-wrap: anywhere;
  }

  .timeline-journey-row__link {
    min-width: 0;
    padding: 0;
    border: 0;
    background: transparent;
    color: hsl(var(--brand));
    font-size: var(--font-size-caption);
    line-height: var(--line-height-caption);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    cursor: pointer;

    &:hover {
      text-decoration: underline;
    }

    &:disabled {
      color: hsl(var(--muted-foreground));
      cursor: default;
    }
  }
}

@media (max-width: $bp-sm - 1) {
  .timeline-journey-row__link {
    display: none;
  }
}
</style>
