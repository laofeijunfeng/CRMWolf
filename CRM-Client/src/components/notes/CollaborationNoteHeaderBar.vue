<script setup lang="ts">
/**
 * CollaborationNoteHeaderBar.vue - 供 DetailSplitSheet #focus-title 与 #focus-extra 复用的右栏抬头槽内容
 */
import { History, Sparkles } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import type { CollaborationNotePaneHeaderRef } from './noteFormat'

interface Props {
  part: 'title' | 'actions'
  pane: CollaborationNotePaneHeaderRef | null
}

defineProps<Props>()
</script>

<template>
  <div
    v-if="part === 'title' && pane !== null"
    class="flex min-w-0 items-center gap-space-2 overflow-hidden"
    data-testid="note-split-head-title"
  >
    <span class="shrink-0 whitespace-nowrap text-body-strong font-semibold text-foreground">
      {{ pane.headerTitle }}
    </span>
    <span
      class="inline-flex shrink-0 items-center whitespace-nowrap rounded-pill px-space-2 py-0.5 text-caption font-medium tabular-nums"
      :class="pane.canEdit ? 'bg-brand/10 text-brand' : 'bg-surface-inset text-muted-foreground'"
      data-testid="note-header-version-badge"
    >
      {{ pane.sourceVersionBadge }}
    </span>
    <span
      v-if="pane.updatedTimeStamp !== ''"
      class="min-w-0 flex-1 truncate text-caption text-muted-foreground tabular-nums"
    >
      {{ pane.updatedTimeStamp }}
    </span>
  </div>

  <div
    v-else-if="part === 'actions' && pane !== null"
    class="flex shrink-0 items-center gap-space-2"
    data-testid="note-split-head-actions"
  >
    <Button
      v-if="pane.showHistoryToggle"
      type="button"
      :variant="pane.historyExpanded ? 'secondary' : 'outline'"
      size="sm"
      :class="pane.historyExpanded ? 'border border-brand/40 bg-brand/10 text-brand' : ''"
      data-testid="note-history-toggle-btn"
      @click="pane.toggleHistory()"
    >
      <History class="h-3.5 w-3.5" aria-hidden="true" />
      历史版本
    </Button>

    <Button
      v-if="pane.canRefine"
      type="button"
      variant="outline"
      size="sm"
      :loading="pane.isRefining"
      :disabled="pane.isRefining || !pane.hasRefineContext"
      v-bind="!pane.hasRefineContext ? { title: '暂无可提炼的跟进、旅程或讨论上下文' } : {}"
      data-testid="note-refine-btn"
      @click="pane.handleRefine()"
    >
      <Sparkles v-if="!pane.isRefining" class="h-3.5 w-3.5" aria-hidden="true" />
      {{ pane.isRefining ? '提炼中…' : '重新提炼' }}
    </Button>

    <template v-if="pane.canEdit && !pane.isPreviewingSnapshot">
      <Button
        v-if="pane.isDirty"
        type="button"
        variant="outline"
        size="sm"
        :disabled="pane.saving"
        data-testid="note-cancel-btn"
        @click="pane.handleCancel()"
      >
        取消
      </Button>
      <Button
        type="button"
        variant="default"
        size="sm"
        :loading="pane.saving"
        :disabled="!pane.canSave"
        data-testid="note-save-btn"
        @click="pane.handleSave()"
      >
        保存修改
      </Button>
    </template>
  </div>
</template>
