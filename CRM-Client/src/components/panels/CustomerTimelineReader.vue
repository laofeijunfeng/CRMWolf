<script setup lang="ts">
/**
 * CustomerTimelineReader - 客户动态的右栏阅读抽屉（v2）
 *
 * 取代桌面端的居中阅读弹窗：类型胶囊 / 分数 / 旅程胶囊 / 摘要 / 作者 · 方式 · 时间，
 * 正文放在浅底上；底栏 上一条 / 位置 / 下一条 + 重新整理 + 删除（描边红字）。手机端仍用弹窗。
 */
import { computed } from 'vue'
import { ChevronLeft, ChevronRight, Loader2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import ActivityMarkdownContent from '@/components/ActivityMarkdownContent.vue'
import type { CustomerTimelineActivityItem } from '@/api/customerTimeline'
import { getActivityPrimaryContent, getText } from '@/utils/activityPrimaryContent'
import {
  formatTimelineDateTime,
  getActivityScoreBadge,
  getActivityStatusNotice,
  getActivityTypePill
} from '@/utils/customerTimeline'
import CustomerTimelinePill from './CustomerTimelinePill.vue'

const props = withDefaults(defineProps<{
  item: CustomerTimelineActivityItem
  /** 已加载动态中的位置，从 1 开始；总数为已加载条数 */
  position: number
  total: number
  hasPrev: boolean
  hasNext: boolean
  loadingNext?: boolean
  canDelete: boolean
  canProcess: boolean
  retrying: boolean
}>(), {
  loadingNext: false,
})

const emit = defineEmits<{
  prev: []
  next: []
  process: []
  delete: []
  'view-journey': [journeyPublicId: string]
}>()

const activity = computed(() => props.item.activity)
const typePill = computed(() => getActivityTypePill(activity.value))
const scoreBadge = computed(() => getActivityScoreBadge(activity.value))
const statusNotice = computed(() => getActivityStatusNotice(activity.value))
/** 图 69「关键信息 · 下一步」：整理出的下一步动作与时间 */
const nextAction = computed<string>(() => {
  const action = activity.value.next_action?.trim()
  if (action === undefined || action === '') return ''
  const when = activity.value.next_follow_time
  return when !== null && when !== undefined && when !== '' ? `${when.slice(0, 16).replace('T', ' ')} · ${action}` : action
})

const meta = computed(() => {
  const creator = getText(activity.value.creator_info?.name) || '系统'
  return `${creator} · ${activity.value.method ?? activity.value.activity_label} · ${formatTimelineDateTime(props.item.occurred_at)}`
})
</script>

<template>
  <div class="timeline-reader" data-testid="timeline-reader">
    <div class="timeline-reader__scroll">
      <div class="timeline-reader__head">
        <div class="timeline-reader__pills">
          <CustomerTimelinePill :label="typePill.label" :tone="typePill.tone" />
          <CustomerTimelinePill
            v-if="scoreBadge !== null"
            :label="scoreBadge.label"
            :tone="scoreBadge.tone"
          />
          <CustomerTimelinePill
            v-if="item.journey !== null"
            :label="item.journey.name"
            capsule
            :interactive="item.journey.status !== 'ARCHIVED'"
            @click="emit('view-journey', item.journey.public_id)"
          />
        </div>
        <h3 class="timeline-reader__title">{{ activity.display_summary }}</h3>
        <p class="timeline-reader__meta">{{ meta }}</p>
        <p
          v-if="statusNotice !== null"
          class="timeline-reader__notice"
          :data-tone="statusNotice.state === 'failed' ? 'danger' : undefined"
          :data-activity-processing-status="statusNotice.state"
        >
          <Loader2 v-if="statusNotice.state === 'pending'" class="timeline-reader__spinner" />
          {{ statusNotice.text }}
        </p>
      </div>

      <div class="timeline-reader__body">
        <ActivityMarkdownContent :content="getActivityPrimaryContent(activity, { markdown: true })" />
      </div>

      <section v-if="nextAction !== ''" class="timeline-reader__next">
        <h3 class="timeline-reader__next-title">下一步</h3>
        <p class="timeline-reader__next-text">{{ nextAction }}</p>
      </section>
    </div>

    <footer class="timeline-reader__footer" data-testid="timeline-reader-footer">
      <div class="timeline-reader__pager">
        <Button
          type="button"
          variant="outline"
          :disabled="!hasPrev"
          data-testid="timeline-reading-prev"
          @click="emit('prev')"
        >
          <ChevronLeft class="timeline-reader__pager-icon" />
          上一条
        </Button>
        <span class="timeline-reader__position tabular-nums" data-testid="timeline-reading-position">{{ position }} / {{ total }}</span>
        <Button
          type="button"
          variant="outline"
          :disabled="!hasNext || loadingNext"
          data-testid="timeline-reading-next"
          @click="emit('next')"
        >
          下一条
          <Loader2 v-if="loadingNext" class="timeline-reader__pager-icon timeline-reader__spinner" />
          <ChevronRight v-else class="timeline-reader__pager-icon" />
        </Button>
      </div>
      <div class="timeline-reader__actions">
        <Button
          v-if="canProcess"
          type="button"
          variant="outline"
          data-testid="timeline-reading-process"
          :disabled="retrying"
          data-activity-retry-btn
          @click="emit('process')"
        >
          {{ retrying ? '正在重新整理…' : '重新整理' }}
        </Button>
        <Button
          v-if="canDelete"
          type="button"
          variant="outline-danger"
          data-testid="timeline-reading-delete"
          @click="emit('delete')"
        >
          删除
        </Button>
      </div>
    </footer>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.timeline-reader {
  display: flex;
  flex-direction: column;
  flex: 1 1 auto;
  min-height: 0;
  background: hsl(var(--card));
}

.timeline-reader__scroll {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  padding: $space-4 $space-6 $space-6;
}

.timeline-reader__head {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.timeline-reader__pills {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.timeline-reader__title {
  margin: 0;
  font-size: var(--font-size-body-strong);
  line-height: var(--line-height-body-strong);
  font-weight: 600;
  color: hsl(var(--foreground));
  overflow-wrap: anywhere;
}

.timeline-reader__meta {
  margin: 0;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  color: hsl(var(--muted-foreground));
}

.timeline-reader__notice {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin: 0;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  color: hsl(var(--muted-foreground));
}

.timeline-reader__spinner {
  width: var(--icon-xs);
  height: var(--icon-xs);
  animation: spin 1s linear infinite;
}

.timeline-reader__body {
  margin-top: $space-4;
  padding: $space-4;
  border-radius: var(--radius-lg);
  background: var(--surface-inset);
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  color: hsl(var(--foreground));
}

.timeline-reader__next {
  margin-top: $space-4;
  padding: $space-3 $space-4;
  border-radius: var(--radius-lg);
  background: var(--surface-inset);
}

.timeline-reader__next-title {
  margin: 0 0 2px;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 600;
  color: hsl(var(--foreground));
}

.timeline-reader__next-text {
  margin: 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  color: hsl(var(--muted-foreground));
}

.timeline-reader__footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: $space-2;
  flex: none;
  padding: $space-4 $space-6;
  border-top: 1px solid var(--hairline);
}

.timeline-reader__pager,
.timeline-reader__actions {
  display: inline-flex;
  align-items: center;
  gap: $space-2;
}

.timeline-reader__position {
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  color: hsl(var(--muted-foreground));
}

.timeline-reader__pager-icon {
  width: var(--icon-sm);
  height: var(--icon-sm);
}
</style>
