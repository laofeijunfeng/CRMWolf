<script setup lang="ts">
/**
 * CollaborationNoteHeaderBar.vue - 供 DetailSplitSheet #focus-title 与 #focus-extra 复用的右栏抬头槽内容
 */
import { ExternalLink } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import type { CollaborationNotePaneHeaderRef } from './noteFormat'

interface Props {
  part: 'title' | 'actions'
  pane: CollaborationNotePaneHeaderRef | null
  showViewJourney?: boolean
}

withDefaults(defineProps<Props>(), {
  showViewJourney: false,
})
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
      v-if="pane.sharedScopeLabel !== ''"
      class="inline-flex shrink-0 items-center whitespace-nowrap rounded-sm px-space-2 py-0.5 text-caption font-medium"
      :class="pane.canEdit ? 'bg-brand/10 text-brand' : 'bg-surface-inset text-muted-foreground'"
    >
      {{ pane.sharedScopeLabel }}
    </span>
    <span class="min-w-0 flex-1 truncate text-caption text-muted-foreground tabular-nums">
      {{ pane.versionStamp }}
    </span>
  </div>

  <div
    v-else-if="part === 'actions' && pane !== null"
    class="flex shrink-0 items-center gap-space-2"
    data-testid="note-split-head-actions"
  >
    <Button
      v-if="showViewJourney && pane.linkedJourneyPublicId !== null && pane.linkedJourneyPublicId !== ''"
      type="button"
      variant="ghost"
      size="sm"
      data-testid="note-view-journey-btn"
      @click="pane.handleViewJourney()"
    >
      <ExternalLink class="h-3.5 w-3.5" aria-hidden="true" />
      查看所属旅程
    </Button>
    <template v-if="pane.canEdit">
      <Button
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
        保存笔记
      </Button>
    </template>
  </div>
</template>
