<script setup lang="ts">
/**
 * Path-2 待办「仅标记完成」轻量单行轨迹卡。
 *
 * 仅作内部留痕，绝不刷新最近触达时间；零左侧彩边，业务类型标签统一中性灰。
 */
import { computed } from 'vue'
import { CheckCircle2 } from 'lucide-vue-next'
import type { CustomerTimelineTodoCompletionItem } from '@/api/customerTimeline'
import { getTodoBusinessTypeLabel } from '@/components/todo/todoUtils'
import { formatTimelineTime } from '@/utils/customerTimeline'

const props = defineProps<{
  item: CustomerTimelineTodoCompletionItem
}>()

const completion = computed(() => props.item.todo_completion)
const actorName = computed(() => {
  const raw = completion.value.actor_name?.trim() ?? ''
  return raw !== '' ? raw : '同事'
})
const businessTypeLabel = computed(() => {
  const raw = completion.value.business_type_label.trim()
  return raw !== '' ? raw : getTodoBusinessTypeLabel(completion.value.business_type)
})
const completionNote = computed(() => completion.value.completion_note?.trim() ?? '')
const linkedEntityLabel = computed(() => {
  if (!completion.value.can_view_linked_entity) return ''
  return completion.value.linked_entity_label?.trim() ?? ''
})
</script>

<template>
  <article
    class="flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5 rounded-xl border border-hairline bg-card px-3.5 py-2.5 text-body text-foreground"
    data-testid="timeline-todo-completion"
    :data-todo-completion-id="completion.public_id"
  >
    <div class="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-1">
      <span
        class="tone-surface inline-flex size-5 shrink-0 items-center justify-center rounded-full"
        data-tone="success"
        aria-hidden="true"
      >
        <CheckCircle2 class="size-3.5" />
      </span>

      <span class="min-w-0 break-words leading-snug">
        <strong class="font-semibold text-foreground">{{ actorName }}</strong>
        <span class="text-muted-foreground"> 完成了待办</span>
        <span class="font-medium text-foreground">「{{ completion.title }}」</span>
      </span>

      <span
        class="inline-flex shrink-0 items-center rounded-md bg-muted px-2 py-0.5 text-caption font-medium text-muted-foreground"
        data-testid="timeline-todo-completion-type"
      >
        {{ businessTypeLabel }}
      </span>

      <span
        v-if="linkedEntityLabel !== ''"
        class="inline-flex max-w-44 shrink-0 items-center truncate rounded-md border border-hairline bg-card px-1.5 py-0.5 text-caption text-muted-foreground"
      >
        {{ linkedEntityLabel }}
      </span>

      <span
        v-if="completionNote !== ''"
        class="min-w-0 break-words text-caption text-muted-foreground"
        data-testid="timeline-todo-completion-note"
      >
        · 备注：{{ completionNote }}
      </span>
    </div>

    <div class="ml-auto flex shrink-0 items-center gap-2">
      <span
        class="inline-flex items-center rounded-md bg-muted px-2 py-0.5 text-caption text-muted-foreground"
        data-testid="timeline-todo-completion-trace-badge"
      >
        内部轨迹 · 不计触达
      </span>
      <time
        class="whitespace-nowrap text-caption tabular-nums text-muted-foreground"
        :datetime="item.occurred_at"
      >
        {{ formatTimelineTime(item.occurred_at) }}
      </time>
    </div>
  </article>
</template>
