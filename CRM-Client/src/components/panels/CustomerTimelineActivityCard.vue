<script setup lang="ts">
/**
 * Customer activity entry in the timeline. Collapsed: one-line AI summary + one-line source.
 * Short bodies expand in place (full Markdown, next step, actions); long-form bodies
 * and meeting notes open the reader instead (right pane on desktop, dialog on mobile),
 * so the timeline never nests a scroll box.
 *
 * v2: on desktop (>= 768px) the entry sits directly on the paper — no card chrome;
 * the expanded body is an inset block. Mobile keeps the card skin.
 */
import { computed } from 'vue'
import { CalendarClock, ChevronDown, ChevronUp, Loader2, Maximize2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import ActivityMarkdownContent from '@/components/ActivityMarkdownContent.vue'
import type { CustomerTimelineActivityItem } from '@/api/customerTimeline'
import { getActivityPrimaryContent, getText, isActivityProcessing } from '@/utils/activityPrimaryContent'
import { stripInternalActionIds } from '@/utils/activityMarkdown'
import {
  formatTimelineTime,
  getActivityScoreBadge,
  getActivityStatusNotice,
  getActivityTypePill,
  isActivityLongForm
} from '@/utils/customerTimeline'
import CustomerTimelinePill from './CustomerTimelinePill.vue'

const props = defineProps<{
  item: CustomerTimelineActivityItem
  expanded: boolean
  /** 当前正在右栏阅读的这一条 */
  highlighted?: boolean
  canDelete: boolean
  canProcess: boolean
  retrying: boolean
}>()

const emit = defineEmits<{
  toggle: []
  /** trigger = 被点的那一行抬头，右栏关闭后焦点还给它 */
  'open-reading': [trigger?: HTMLElement]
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
const isLongForm = computed(() => isActivityLongForm(activity.value))
// A row that grew long while expanded (e.g. AI processing finished) falls back to collapsed.
const isExpanded = computed(() => props.expanded && !isLongForm.value)
/** 点抬头：长文去右栏读（把抬头自己作为焦点归还目标），短文原地展开 */
const handleHeadClick = (event: MouseEvent | KeyboardEvent): void => {
  if (!isLongForm.value) {
    emit('toggle')
    return
  }
  const trigger = event.currentTarget instanceof HTMLElement ? event.currentTarget : undefined
  emit('open-reading', trigger)
}
</script>

<template>
  <article
    class="timeline-activity-card"
    :class="{ 'is-expanded': isExpanded, 'is-processing': isActivityProcessing(activity), 'is-highlighted': highlighted }"
    data-testid="timeline-activity"
    :data-expanded="isExpanded"
    :data-activity-id="item.id"
  >
    <div
      class="timeline-activity-card__head"
      tabindex="-1"
      @click="handleHeadClick($event)"
      @keydown.enter.prevent="handleHeadClick($event)"
    >
      <div class="timeline-activity-card__row">
        <CustomerTimelinePill :label="typePill.label" :tone="typePill.tone" />
        <span class="timeline-activity-card__summary" data-testid="timeline-activity-summary">
          {{ activity.display_summary }}
        </span>
        <Tooltip v-if="scoreBadge !== null">
          <TooltipTrigger as-child>
            <span class="timeline-activity-card__score">
              <CustomerTimelinePill :label="scoreBadge.label" :tone="scoreBadge.tone" />
            </span>
          </TooltipTrigger>
          <TooltipContent>{{ scoreBadge.hint }}</TooltipContent>
        </Tooltip>
        <time class="timeline-activity-card__time" :datetime="item.occurred_at">
          {{ formatTimelineTime(item.occurred_at) }}
        </time>
        <Tooltip v-if="isLongForm">
          <TooltipTrigger as-child>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              class="timeline-activity-card__icon-btn timeline-activity-card__icon-btn--reading"
              aria-label="阅读全文"
              data-testid="timeline-activity-open-reading"
              @click.stop="emit('open-reading')"
            >
              <Maximize2 />
            </Button>
          </TooltipTrigger>
          <TooltipContent>阅读全文</TooltipContent>
        </Tooltip>
        <Button
          v-else
          type="button"
          variant="ghost"
          size="icon-sm"
          class="timeline-activity-card__icon-btn"
          :aria-expanded="isExpanded"
          :aria-label="isExpanded ? '收起' : '展开'"
          data-testid="timeline-activity-toggle"
          @click.stop="emit('toggle')"
        >
          <ChevronUp v-if="isExpanded" />
          <ChevronDown v-else />
        </Button>
      </div>
      <div class="timeline-activity-card__meta">
        <span class="timeline-activity-card__byline">{{ creatorName }} · {{ activity.method }}</span>
        <CustomerTimelinePill
          v-if="item.journey !== null"
          :label="item.journey.name"
          capsule
          :interactive="item.journey.status !== 'ARCHIVED'"
          @click="emit('view-journey', item.journey.public_id)"
        />
      </div>
    </div>

    <div v-if="isExpanded" class="timeline-activity-card__detail">
      <p
        v-if="statusNotice !== null"
        class="timeline-activity-card__notice"
        :data-tone="statusNotice.state === 'failed' ? 'danger' : undefined"
        :data-activity-processing-status="statusNotice.state"
      >
        <Loader2 v-if="statusNotice.state === 'pending'" class="timeline-activity-card__spinner" />
        {{ statusNotice.text }}
      </p>
      <div class="timeline-activity-card__body">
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

// 手机：沿用卡片皮肤（v2 手机端不动）
.timeline-activity-card {
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius-lg);
  background: hsl(var(--card));
  transition: background-color var(--duration-base) var(--ease-standard), border-color var(--duration-base) var(--ease-standard);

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

.timeline-activity-card__icon-btn--reading {
  border-radius: var(--radius-sm);
  background: hsl(var(--brand) / 0.1);
  color: hsl(var(--brand));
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
  padding: $space-3;
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius-md);
  background: hsl(var(--muted) / 0.5);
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

// 桌面（v2 纸面）：去卡片框；一行摘要 + 一行来源；展开正文用浅底
@media (min-width: $bp-sm) {
  .timeline-activity-card {
    border: 0;
    border-radius: 0;
    background: transparent;

    &.is-processing {
      background: transparent;
    }

    &.is-expanded,
    &.is-highlighted {
      border: 0;
      background: var(--wash-hover);
    }

    &.is-highlighted {
      border-radius: var(--radius-md);
    }
  }

  .timeline-activity-card__head {
    gap: 4px;
    padding: 6px 8px 10px;
    border-bottom: 1px solid var(--hairline);
    border-radius: var(--radius-md);
    transition: background-color var(--duration-base) var(--ease-standard);

    &:hover {
      background: var(--wash-hover);
    }
  }

  .timeline-activity-card__summary {
    font-weight: 600;
  }

  .timeline-activity-card__time,
  .timeline-activity-card__byline {
    line-height: var(--line-height-caption);
  }

  // 行内容与节点列同一起点（设计稿 .titem__c 6px 0 10px）
  .timeline-activity-card__head {
    padding: 6px 0 10px;
  }

  .timeline-activity-card__icon-btn {
    opacity: 0;
  }

  .timeline-activity-card__head:hover .timeline-activity-card__icon-btn,
  .timeline-activity-card__head:focus-within .timeline-activity-card__icon-btn {
    opacity: 1;
  }

  .timeline-activity-card__detail {
    padding: 0 8px 10px;
  }

  .timeline-activity-card__body {
    border: 0;
    border-radius: var(--radius-lg);
    background: var(--surface-inset);
  }
}
</style>
