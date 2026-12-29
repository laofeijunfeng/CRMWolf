<script setup lang="ts">
/** Full-text reader for timeline activities with prev/next paging over loaded items. */
import { computed, ref, watch } from 'vue'
import { ChevronLeft, ChevronRight, FileText, Loader2 } from 'lucide-vue-next'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import ActivityMarkdownContent from '@/components/ActivityMarkdownContent.vue'
import type { CustomerTimelineActivityItem } from '@/api/customerTimeline'
import { getActivityPrimaryContent, getText } from '@/utils/activityPrimaryContent'
import {
  formatTimelineDateTime,
  getActivityStatusNotice,
  getActivityTypePill
} from '@/utils/customerTimeline'
import CustomerTimelinePill from './CustomerTimelinePill.vue'

const props = withDefaults(defineProps<{
  open: boolean
  item: CustomerTimelineActivityItem | null
  hasPrev: boolean
  hasNext: boolean
  loadingNext?: boolean
  canDelete: boolean
  canProcess: boolean
  retrying: boolean
  elevated?: boolean
}>(), {
  loadingNext: false,
  elevated: false
})

const emit = defineEmits<{
  'update:open': [open: boolean]
  prev: []
  next: []
  process: []
  delete: []
  'view-journey': [journeyPublicId: string]
}>()

const activity = computed(() => props.item?.activity ?? null)
const typePill = computed(() => (activity.value !== null ? getActivityTypePill(activity.value) : null))
const statusNotice = computed(() => (activity.value !== null ? getActivityStatusNotice(activity.value) : null))
const showOriginal = ref(false)
watch(() => props.item?.id, () => {
  showOriginal.value = false
})
const hasDistinctOriginal = computed(() => {
  const current = activity.value
  if (current === null) return false
  const summary = current.summary?.trim() ?? ''
  const source = current.source_content.trim()
  return summary !== '' && source !== '' && summary !== source
})
const meta = computed(() => {
  if (props.item === null || activity.value === null) return ''
  const creator = getText(activity.value.creator_info?.name) || '系统'
  return `${creator} · ${activity.value.method} · ${formatTimelineDateTime(props.item.occurred_at)}`
})
</script>

<template>
  <Dialog :open="open && item !== null" @update:open="emit('update:open', $event)">
    <DialogContent
      size="lg"
      v-bind="elevated ? { elevated: true } : {}"
      class="timeline-reading-dialog"
    >
      <template v-if="item !== null && activity !== null">
        <DialogHeader class="timeline-reading-dialog__header">
          <div class="timeline-reading-dialog__pills">
            <CustomerTimelinePill v-if="typePill !== null" :label="typePill.label" :tone="typePill.tone" />
            <CustomerTimelinePill
              v-if="activity.source_task !== null && activity.source_task !== undefined"
              :label="activity.source_task.business_type_label"
            />
            <CustomerTimelinePill
              v-if="item.journey !== null"
              :label="item.journey.name"
              capsule
              :interactive="item.journey.status !== 'ARCHIVED'"
              @click="emit('view-journey', item.journey.public_id)"
            />
            <Button
              v-if="hasDistinctOriginal"
              type="button"
              variant="ghost"
              size="sm"
              class="ml-auto h-6 gap-1 px-2 text-caption text-muted-foreground"
              data-testid="timeline-reading-toggle-original"
              @click="showOriginal = !showOriginal"
            >
              <FileText class="size-icon-xs" aria-hidden="true" />
              {{ showOriginal ? '查看 AI 整理' : '查看原文' }}
            </Button>
          </div>
          <DialogTitle class="timeline-reading-dialog__title">{{ activity.display_summary }}</DialogTitle>
          <DialogDescription class="timeline-reading-dialog__meta">{{ meta }}</DialogDescription>
        </DialogHeader>

        <div class="timeline-reading-dialog__body">
          <p
            v-if="statusNotice !== null"
            class="timeline-reading-dialog__notice"
            :data-tone="statusNotice.state === 'failed' ? 'danger' : undefined"
            :data-activity-processing-status="statusNotice.state"
          >
            <Loader2 v-if="statusNotice.state === 'pending'" class="timeline-reading-dialog__spinner" />
            {{ statusNotice.text }}
          </p>
          <div
            v-if="showOriginal"
            class="whitespace-pre-wrap break-words rounded-lg border border-hairline bg-muted/40 p-3 text-body text-foreground"
            data-testid="timeline-reading-original-content"
          >
            {{ activity.source_content }}
          </div>
          <ActivityMarkdownContent v-else :content="getActivityPrimaryContent(activity, { markdown: true })" />
        </div>

        <DialogFooter class="timeline-reading-dialog__footer">
          <div class="timeline-reading-dialog__paging">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              :disabled="!hasPrev"
              data-testid="timeline-reading-prev"
              @click="emit('prev')"
            >
              <ChevronLeft class="timeline-reading-dialog__paging-icon" />
              上一条
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              :disabled="!hasNext || loadingNext"
              data-testid="timeline-reading-next"
              @click="emit('next')"
            >
              下一条
              <Loader2 v-if="loadingNext" class="timeline-reading-dialog__paging-icon timeline-reading-dialog__spinner" />
              <ChevronRight v-else class="timeline-reading-dialog__paging-icon" />
            </Button>
          </div>
          <div class="timeline-reading-dialog__actions">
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
              data-testid="timeline-reading-delete"
              @click="emit('delete')"
            >
              删除
            </Button>
          </div>
        </DialogFooter>
      </template>
    </DialogContent>
  </Dialog>
</template>

<style lang="scss">
@use '@/styles/tokens.scss' as *;

/* 非 scoped：DialogContent 经 Portal 渲染，scoped data 属性不随 class 传递 */
/* 弹性列而非固定网格行：移动端 DialogContent 会多渲染一个拖拽条子元素 */
.timeline-reading-dialog {
  display: flex;
  flex-direction: column;
  max-height: min(80vh, 80dvh);
  overflow: hidden;
}

@media (max-width: 767px) {
  .timeline-reading-dialog {
    height: 100dvh;
    max-height: 100dvh;
    border-radius: 0 !important;
  }
}

.timeline-reading-dialog__header {
  flex-shrink: 0;
  gap: $space-2;
  padding-right: $space-6;
}

.timeline-reading-dialog__pills {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: $space-2;
}


.timeline-reading-dialog__title {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  line-height: 1.4;
}

.timeline-reading-dialog__meta {
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
}

.timeline-reading-dialog__body {
  flex: 1 1 auto;
  display: grid;
  align-content: start;
  gap: $space-3;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
}

.timeline-reading-dialog__notice {
  display: inline-flex;
  align-items: center;
  gap: $space-1;
  margin: 0;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
}

.timeline-reading-dialog__spinner {
  animation: timeline-reading-spin 1s linear infinite;
}

.timeline-reading-dialog__footer {
  flex-shrink: 0;
  display: flex;
  flex-direction: row;
  align-items: center;
  justify-content: space-between;
  gap: $space-2;
  padding-top: $space-3;
  border-top: 1px solid hsl(var(--border));
}

.timeline-reading-dialog__paging,
.timeline-reading-dialog__actions {
  display: inline-flex;
  align-items: center;
  gap: $space-1;
}

.timeline-reading-dialog__paging-icon {
  width: var(--icon-xs);
  height: var(--icon-xs);
}

@keyframes timeline-reading-spin {
  to { transform: rotate(360deg); }
}
</style>
