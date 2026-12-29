<script setup lang="ts">
/**
 * CollaborationNoteHistoryPanel.vue - 底部可折叠历史版本快照条
 */
import { ChevronDown, Eye, History, RefreshCw, RotateCcw } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import type { CollaborationNoteVersionSummary } from '@/api/collaborationNote'
import { formatNoteRelativeTime } from './noteFormat'

interface Props {
  open: boolean
  loading?: boolean | undefined
  error?: string | null | undefined
  versions: readonly CollaborationNoteVersionSummary[]
  total: number
  canRestore: boolean
  previewVersionPublicId?: string | null | undefined
  restoringVersionPublicId?: string | null | undefined
}

withDefaults(defineProps<Props>(), {
  loading: false,
  error: null,
  previewVersionPublicId: null,
  restoringVersionPublicId: null,
})

const emit = defineEmits<{
  close: []
  retry: []
  preview: [version: CollaborationNoteVersionSummary]
  restore: [version: CollaborationNoteVersionSummary]
}>()
</script>

<template>
  <section
    v-if="open"
    class="flex flex-none flex-col gap-space-2 border-t border-hairline bg-surface-inset px-space-4 py-space-3 sm:px-space-6"
    aria-label="历史版本快照"
    data-testid="note-history-panel"
  >
    <div class="flex items-center justify-between gap-space-2">
      <div class="flex min-w-0 items-center gap-space-2 text-caption text-muted-foreground">
        <History class="h-3.5 w-3.5 shrink-0 text-brand" aria-hidden="true" />
        <span class="truncate font-medium text-foreground">
          历史版本快照（共 {{ total }} 版 · 每次 AI 提炼或人工保存自动存一版，随时一键恢复）
        </span>
      </div>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        class="shrink-0"
        data-testid="note-history-collapse-btn"
        @click="emit('close')"
      >
        收起
        <ChevronDown class="h-3.5 w-3.5" aria-hidden="true" />
      </Button>
    </div>

    <div
      v-if="error !== null && error !== ''"
      class="flex items-center justify-between gap-space-2 rounded-md border border-hairline bg-card px-space-3 py-space-2 text-caption text-muted-foreground"
    >
      <span>{{ error }}</span>
      <Button type="button" variant="outline" size="sm" @click="emit('retry')">
        <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
        重试
      </Button>
    </div>

    <div
      v-else-if="loading && versions.length === 0"
      class="py-space-2 text-caption text-muted-foreground"
    >
      正在加载历史版本…
    </div>

    <div
      v-else-if="versions.length === 0"
      class="py-space-2 text-caption text-muted-foreground"
      data-testid="note-history-empty"
    >
      暂无历史版本快照
    </div>

    <div
      v-else
      class="flex gap-space-2 overflow-x-auto pb-space-1"
      data-testid="note-history-list"
    >
      <article
        v-for="item in versions"
        :key="item.public_id"
        class="flex w-64 shrink-0 flex-col justify-between gap-space-2 rounded-lg border bg-card p-space-3 transition-colors"
        :class="
          previewVersionPublicId === item.public_id
            ? 'border-brand/40 bg-brand/5'
            : 'border-hairline hover:border-brand/30'
        "
        :data-testid="`note-history-item-v${item.version}`"
      >
        <div class="flex flex-col gap-space-1">
          <div class="flex items-center justify-between gap-space-2">
            <span class="truncate text-caption font-semibold text-foreground tabular-nums">
              v{{ item.version }} · {{ item.source_label }}
            </span>
            <span
              v-if="item.is_current"
              class="shrink-0 rounded-pill bg-brand/10 px-space-2 py-0.5 text-caption font-medium text-brand"
            >
              当前
            </span>
          </div>

          <div class="truncate text-caption text-muted-foreground">
            <span>{{ formatNoteRelativeTime(item.created_time) || item.created_time }}</span>
            <span v-if="item.actor?.name"> · {{ item.actor.name }}</span>
          </div>

          <p
            v-if="item.trigger_summary"
            class="m-0 truncate text-caption text-muted-foreground"
            :title="item.trigger_summary"
          >
            触发：{{ item.trigger_summary }}
          </p>

          <p
            v-if="item.change_summary"
            class="m-0 line-clamp-2 break-words text-caption leading-relaxed text-foreground"
          >
            {{ item.change_summary }}
          </p>
        </div>

        <div class="flex items-center gap-space-1 pt-space-1">
          <Button
            type="button"
            :variant="previewVersionPublicId === item.public_id ? 'default' : 'outline'"
            size="sm"
            class="flex-1"
            :data-testid="`note-version-preview-v${item.version}`"
            @click="emit('preview', item)"
          >
            <Eye class="h-3.5 w-3.5" aria-hidden="true" />
            {{ previewVersionPublicId === item.public_id ? '预览中' : '查看快照' }}
          </Button>
          <Button
            v-if="canRestore && !item.is_current"
            type="button"
            variant="ghost"
            size="sm"
            :loading="restoringVersionPublicId === item.public_id"
            :disabled="restoringVersionPublicId !== null"
            :data-testid="`note-version-restore-v${item.version}`"
            @click="emit('restore', item)"
          >
            <RotateCcw class="h-3.5 w-3.5" aria-hidden="true" />
            恢复此版本
          </Button>
        </div>
      </article>
    </div>
  </section>
</template>
