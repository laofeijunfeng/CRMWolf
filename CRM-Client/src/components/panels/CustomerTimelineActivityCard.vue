<script setup lang="ts">
/**
 * Customer activity card in the timeline. Collapsed: one-line AI summary.
 * Expanded: full Markdown body in a capped scroll box, next step and actions.
 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { CalendarClock, ChevronDown, ChevronUp, Loader2, Maximize2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import ActivityMarkdownContent from '@/components/ActivityMarkdownContent.vue'
import type { CustomerTimelineActivityItem } from '@/api/customerTimeline'
import { getActivityPrimaryContent, getText, isActivityProcessing } from '@/utils/activityPrimaryContent'
import { stripInternalActionIds } from '@/utils/activityMarkdown'
import {
  formatTimelineTime,
  getActivityScoreBadge,
  getActivityStatusNotice,
  getActivityTypePill,
  getJourneyColorVar
} from '@/utils/customerTimeline'
import CustomerTimelinePill from './CustomerTimelinePill.vue'

const props = defineProps<{
  item: CustomerTimelineActivityItem
  expanded: boolean
  canDelete: boolean
  canProcess: boolean
  retrying: boolean
}>()

const emit = defineEmits<{
  toggle: []
  'open-reading': []
  process: []
  delete: []
  'view-journey': [journeyPublicId: string]
}>()

const activity = computed(() => props.item.activity)
const typePill = computed(() => getActivityTypePill(activity.value))
const scoreBadge = computed(() => getActivityScoreBadge(activity.value))
const statusNotice = computed(() => getActivityStatusNotice(activity.value))
const creatorName = computed(() => getText(activity.value.creator_info?.name) || '系统')
const nextStep = computed(() => {
  const followTime = activity.value.next_follow_time
  const parts = [
    followTime !== null && followTime !== '' ? `下次跟进 ${formatTimelineTime(followTime)}` : '',
    getText(stripInternalActionIds(activity.value.next_action))
  ]
  return parts.filter((part) => part !== '').join(' · ')
})
const hasFooter = computed(() => nextStep.value !== '' || props.canProcess || props.canDelete)

// Bottom fade only while more content remains below the fold of the capped body.
const bodyRef = ref<HTMLElement | null>(null)
const showFade = ref(false)
let resizeObserver: ResizeObserver | null = null

const measureFade = (): void => {
  const el = bodyRef.value
  showFade.value = el !== null && el.scrollHeight - el.scrollTop - el.clientHeight > 1
}

watch(bodyRef, (el) => {
  resizeObserver?.disconnect()
  resizeObserver = null
  if (el === null) {
    showFade.value = false
    return
  }
  if (typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver(measureFade)
    resizeObserver.observe(el)
    if (el.firstElementChild !== null) resizeObserver.observe(el.firstElementChild)
  }
  void nextTick(measureFade)
}, { flush: 'post' })

onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  resizeObserver = null
})
</script>

<template>
  <article
    class="timeline-activity-card"
    :class="{ 'is-expanded': expanded, 'is-processing': isActivityProcessing(activity) }"
    data-testid="timeline-activity"
    :data-expanded="expanded"
  >
    <div class="timeline-activity-card__head" @click="emit('toggle')">
      <div class="timeline-activity-card__row">
        <CustomerTimelinePill :label="typePill.label" :tone="typePill.tone" />
        <span class="timeline-activity-card__summary" data-testid="timeline-activity-summary">
          {{ activity.display_summary }}
        </span>
        <span v-if="scoreBadge !== null" class="timeline-activity-card__score" :title="scoreBadge.hint">
          <CustomerTimelinePill :label="scoreBadge.label" :tone="scoreBadge.tone" />
        </span>
        <time class="timeline-activity-card__time" :datetime="item.occurred_at">
          {{ formatTimelineTime(item.occurred_at) }}
        </time>
        <Button
          v-if="expanded"
          type="button"
          variant="ghost"
          size="icon-sm"
          class="timeline-activity-card__icon-btn timeline-activity-card__icon-btn--filled"
          aria-label="阅读全文"
          title="阅读全文"
          data-testid="timeline-activity-open-reading"
          @click.stop="emit('open-reading')"
        >
          <Maximize2 />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          class="timeline-activity-card__icon-btn"
          :aria-expanded="expanded"
          :aria-label="expanded ? '收起' : '展开'"
          data-testid="timeline-activity-toggle"
          @click.stop="emit('toggle')"
        >
          <ChevronUp v-if="expanded" />
          <ChevronDown v-else />
        </Button>
      </div>
      <div class="timeline-activity-card__meta">
        <span class="timeline-activity-card__byline">{{ creatorName }} · {{ activity.method }}</span>
        <CustomerTimelinePill
          v-if="item.journey !== null"
          :label="item.journey.name"
          :dot-color="getJourneyColorVar(item.journey.public_id)"
          :interactive="item.journey.status !== 'ARCHIVED'"
          @click="emit('view-journey', item.journey.public_id)"
        />
      </div>
    </div>

    <div v-if="expanded" class="timeline-activity-card__detail">
      <p
        v-if="statusNotice !== null"
        class="timeline-activity-card__notice"
        :data-tone="statusNotice.state === 'failed' ? 'danger' : undefined"
        :data-activity-processing-status="statusNotice.state"
      >
        <Loader2 v-if="statusNotice.state === 'pending'" class="timeline-activity-card__spinner" />
        {{ statusNotice.text }}
      </p>
      <div
        ref="bodyRef"
        class="timeline-activity-card__body"
        :class="{ 'has-fade': showFade }"
        @scroll.passive="measureFade"
      >
        <ActivityMarkdownContent :content="getActivityPrimaryContent(activity, { markdown: true })" />
      </div>
      <div v-if="hasFooter" class="timeline-activity-card__footer">
        <span v-if="nextStep !== ''" class="timeline-activity-card__next">
          <CalendarClock class="timeline-activity-card__next-icon" />
          <span class="timeline-activity-card__next-text">{{ nextStep }}</span>
        </span>
        <span class="timeline-activity-card__actions">
          <Button
            v-if="canProcess"
            type="button"
            variant="ghost"
            size="sm"
            :disabled="retrying"
            data-activity-retry-btn
            @click="emit('process')"
          >
            {{ retrying ? '正在重新整理…' : '重新整理' }}
          </Button>
          <Button
            v-if="canDelete"
            type="button"
            variant="ghost"
            size="sm"
            data-tone="danger"
            data-testid="timeline-activity-delete"
            @click="emit('delete')"
          >
            删除
          </Button>
        </span>
      </div>
    </div>
  </article>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.timeline-activity-card {
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius-lg);
  background: hsl(var(--card));
  transition: background-color 150ms ease, border-color 150ms ease;

  &.is-processing {
    background: color-mix(in srgb, hsl(var(--muted)) 55%, hsl(var(--card)));
  }

  &.is-expanded {
    border-color: color-mix(in srgb, hsl(var(--brand)) 35%, hsl(var(--border)));
    background: hsl(var(--card));
  }
}

.timeline-activity-card__head {
  display: grid;
  gap: $space-2;
  padding: $space-3;
  cursor: pointer;
}

.timeline-activity-card__row,
.timeline-activity-card__meta {
  display: flex;
  align-items: center;
  gap: $space-2;
  min-width: 0;
}

.timeline-activity-card__summary {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  color: hsl(var(--foreground));
  font-size: var(--font-size-body);
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.timeline-activity-card__score {
  display: inline-flex;
  flex-shrink: 0;
}

.timeline-activity-card__time {
  flex-shrink: 0;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  font-variant-numeric: tabular-nums;
}

.timeline-activity-card__icon-btn {
  width: 24px;
  height: 24px;
  min-width: 24px;
  flex-shrink: 0;
  color: hsl(var(--muted-foreground));

  :deep(svg) {
    width: var(--icon-xs);
    height: var(--icon-xs);
  }
}

.timeline-activity-card__icon-btn--filled {
  border-radius: var(--radius-sm);
  background: hsl(var(--muted));
}

.timeline-activity-card__byline {
  min-width: 0;
  overflow: hidden;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.timeline-activity-card__detail {
  display: grid;
  gap: $space-2;
  padding: 0 $space-3 $space-3;
}

.timeline-activity-card__notice {
  display: inline-flex;
  align-items: center;
  gap: $space-1;
  margin: 0;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
}

.timeline-activity-card__spinner {
  width: var(--icon-xs);
  height: var(--icon-xs);
  animation: spin 1s linear infinite;
}

.timeline-activity-card__body {
  max-height: 360px;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: $space-3;
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius-md);
  background: hsl(var(--muted) / 0.5);

  &.has-fade {
    mask-image: linear-gradient(to bottom, black calc(100% - 32px), transparent);
  }
}

.timeline-activity-card__footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: $space-2;
  min-width: 0;
}

.timeline-activity-card__next {
  display: inline-flex;
  align-items: center;
  gap: $space-1;
  min-width: 0;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
}

.timeline-activity-card__next-icon {
  width: var(--icon-xs);
  height: var(--icon-xs);
  flex-shrink: 0;
}

.timeline-activity-card__next-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.timeline-activity-card__actions {
  display: inline-flex;
  flex-shrink: 0;
  gap: $space-1;
  margin-left: auto;
}

@keyframes spin {
  to { transform: rotate(360deg); }
}

// Phone width cannot fit pill, summary, score, time and toggle on one line; give the summary its own row.
@media (max-width: $bp-sm - 1) {
  .timeline-activity-card__row {
    flex-wrap: wrap;
    row-gap: $space-1;
  }

  .timeline-activity-card__summary {
    order: 1;
    flex-basis: 100%;
  }

  .timeline-activity-card__time {
    margin-left: auto;
  }
}
</style>
