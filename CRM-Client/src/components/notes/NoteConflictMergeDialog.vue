<script setup lang="ts">
/**
 * NoteConflictMergeDialog.vue - Q2=A 多人并发版本冲突左右对照合并弹窗
 *
 * 左栏只读展示同事最新版 vN（高亮新增/改动行）；
 * 右栏直接编辑我的合并草稿，支持「追加对方新增段落」「采用 vN 全文」，确认后基于 vN 保存为 v{N+1}。
 */
import { computed, ref, watch } from 'vue'
import { AlertTriangle, Check, CopyPlus, FileCheck2 } from 'lucide-vue-next'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import type { CollaborationNoteResponse } from '@/api/collaborationNote'
import NoteBlockEditor from './NoteBlockEditor.vue'
import {
  appendColleagueAdditions,
  computeColleagueDiffLines,
  formatNoteRelativeTime,
  formatNoteStamp,
} from './noteFormat'

interface Props {
  open: boolean
  elevated?: boolean | undefined
  saving?: boolean | undefined
  latestNote: CollaborationNoteResponse | null
  myDraftTitle: string
  myDraftContent: string
}

const props = withDefaults(defineProps<Props>(), {
  elevated: false,
  saving: false,
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  'confirm-merge': [payload: { title: string; content: string; expectedVersion: number }]
}>()

const mergedTitle = ref('')
const mergedContent = ref('')

watch(
  () => props.open,
  (isOpen) => {
    if (!isOpen) return
    const fallbackTitle = props.latestNote?.title ?? ''
    mergedTitle.value = props.myDraftTitle.trim() !== '' ? props.myDraftTitle : fallbackTitle
    mergedContent.value = props.myDraftContent
  },
  { immediate: true },
)

const latestVersion = computed(() => props.latestNote?.version ?? 0)
const nextVersion = computed(() => latestVersion.value + 1)
const colleagueStamp = computed(() => {
  if (!props.latestNote) return ''
  return formatNoteStamp(
    props.latestNote.updated_by?.name,
    props.latestNote.updated_by?.role_label,
    props.latestNote.updated_time,
    'header',
  )
})

const colleagueSavedSummary = computed(() => {
  if (!props.latestNote) return ''
  const name = props.latestNote.updated_by?.name ?? '同事'
  const rel = formatNoteRelativeTime(props.latestNote.updated_time)
  if (rel === '' || rel === '刚刚') {
    return `${name}刚刚保存了 v${latestVersion.value}`
  }
  return `${name} ${rel}刚保存了 v${latestVersion.value}`
})

const diffLines = computed(() => {
  if (!props.latestNote) return []
  return computeColleagueDiffLines(props.latestNote.content, mergedContent.value)
})

const addedLineCount = computed(() => diffLines.value.filter((line) => line.kind === 'added').length)

const hasTitleDiff = computed(() => {
  if (!props.latestNote) return false
  return props.latestNote.title.trim() !== '' && props.latestNote.title.trim() !== mergedTitle.value.trim()
})

function handleAppendColleagueAdditions(): void {
  if (!props.latestNote) return
  mergedContent.value = appendColleagueAdditions(mergedContent.value, props.latestNote.content)
}

function handleAdoptColleagueFull(): void {
  if (!props.latestNote) return
  mergedTitle.value = props.latestNote.title
  mergedContent.value = props.latestNote.content
}

function handleUseColleagueTitle(): void {
  if (!props.latestNote) return
  mergedTitle.value = props.latestNote.title
}

function handleConfirm(): void {
  if (!props.latestNote) return
  emit('confirm-merge', {
    title: mergedTitle.value.trim(),
    content: mergedContent.value,
    expectedVersion: props.latestNote.version,
  })
}
</script>

<template>
  <Dialog :open="open" @update:open="emit('update:open', $event)">
    <DialogContent
      size="xl"
      :elevated="elevated === true"
      class="flex max-h-[88dvh] flex-col gap-0 overflow-hidden p-0"
      data-testid="note-conflict-merge-dialog"
    >
      <DialogHeader class="border-b border-hairline px-space-6 py-space-4">
        <div class="flex items-center gap-space-2">
          <span
            class="tone-surface inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md"
            data-tone="warning"
            aria-hidden="true"
          >
            <AlertTriangle class="h-4 w-4" />
          </span>
          <DialogTitle class="text-title font-semibold text-foreground">
            版本冲突：对比并合并至 v{{ latestVersion }}
          </DialogTitle>
        </div>
        <DialogDescription class="mt-space-1 text-caption text-muted-foreground">
          {{ colleagueSavedSummary }}。左栏标出了对方的新增或改动行，请确认右侧合并后的内容再保存为 v{{ nextVersion }}。
        </DialogDescription>
      </DialogHeader>

      <div class="grid flex-1 min-h-0 grid-cols-1 divide-y divide-border overflow-y-auto md:grid-cols-2 md:divide-x md:divide-y-0">
        <!-- Left column: read-only colleague latest vN -->
        <section class="flex min-h-0 flex-col bg-card" data-testid="note-merge-colleague-pane">
          <header class="flex flex-wrap items-center justify-between gap-space-2 border-b border-hairline px-space-4 py-space-3">
            <div class="flex items-center gap-space-2">
              <Badge variant="status" data-tone="warning">同事最新版 · v{{ latestVersion }}</Badge>
              <span class="text-caption text-muted-foreground">{{ colleagueStamp }}</span>
            </div>
            <span v-if="addedLineCount > 0" class="text-caption text-muted-foreground">
              高亮 {{ addedLineCount }} 处差异行
            </span>
          </header>

          <div class="flex flex-1 flex-col gap-space-3 overflow-y-auto p-space-4">
            <div
              v-if="latestNote && latestNote.title !== ''"
              class="flex items-center justify-between gap-space-2 rounded-md border border-border bg-surface-inset px-space-3 py-space-2"
            >
              <div class="min-w-0">
                <span class="text-caption text-muted-foreground">标题：</span>
                <span class="text-body font-semibold text-foreground">{{ latestNote.title }}</span>
              </div>
              <Button
                v-if="hasTitleDiff"
                type="button"
                variant="ghost"
                size="sm"
                @click="handleUseColleagueTitle"
              >
                采用此标题
              </Button>
            </div>

            <div class="flex flex-col gap-space-1" data-testid="note-merge-diff-lines">
              <template v-for="line in diffLines" :key="line.lineNumber">
                <div v-if="line.plainText.trim() === ''" class="h-space-2" aria-hidden="true" />
                <div
                  v-else
                  class="flex items-start gap-space-2 break-words rounded-sm px-space-2 py-space-1 text-body leading-relaxed"
                  :class="line.kind === 'added' ? 'tone-surface text-foreground' : 'text-muted-foreground'"
                  :data-tone="line.kind === 'added' ? 'warning' : undefined"
                  :data-diff="line.kind"
                >
                  <span
                    class="w-3.5 shrink-0 text-center font-semibold"
                    :class="line.kind === 'added' ? 'text-tone-warning' : 'text-muted-foreground'"
                    aria-hidden="true"
                  >
                    {{ line.kind === 'added' ? '+' : '·' }}
                  </span>
                  <span class="flex-1 min-w-0">{{ line.plainText }}</span>
                </div>
              </template>
            </div>
          </div>
        </section>

        <!-- Right column: editable merged draft -->
        <section class="flex min-h-0 flex-col bg-card" data-testid="note-merge-draft-pane">
          <header class="flex flex-wrap items-center justify-between gap-space-2 border-b border-hairline px-space-4 py-space-3">
            <span class="text-body font-semibold text-foreground">
              合并后的草稿（保存为 v{{ nextVersion }}）
            </span>
            <div class="flex flex-wrap items-center gap-space-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                :disabled="addedLineCount === 0"
                data-testid="note-merge-append-btn"
                @click="handleAppendColleagueAdditions"
              >
                <CopyPlus class="h-3.5 w-3.5" aria-hidden="true" />
                追加对方新增段落
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                data-testid="note-merge-adopt-btn"
                @click="handleAdoptColleagueFull"
              >
                <FileCheck2 class="h-3.5 w-3.5" aria-hidden="true" />
                采用 v{{ latestVersion }} 全文
              </Button>
            </div>
          </header>

          <div class="flex flex-1 flex-col gap-space-3 overflow-y-auto p-space-4">
            <input
              v-model="mergedTitle"
              type="text"
              maxlength="200"
              placeholder="输入笔记标题"
              aria-label="合并后的笔记标题"
              class="w-full border-0 border-b border-hairline bg-transparent pb-space-2 pt-space-1 text-title font-semibold text-foreground outline-none focus:border-brand"
              data-testid="note-merge-title-input"
            />
            <NoteBlockEditor
              v-model="mergedContent"
              placeholder="编辑合并后的最终协作笔记正文…"
            />
          </div>
        </section>
      </div>

      <DialogFooter class="flex items-center justify-end gap-space-2 border-t border-hairline px-space-6 py-space-4">
        <Button
          type="button"
          variant="outline"
          :disabled="saving"
          @click="emit('update:open', false)"
        >
          返回继续编辑
        </Button>
        <Button
          type="button"
          variant="default"
          :loading="saving === true"
          data-testid="note-merge-confirm-save"
          @click="handleConfirm"
        >
          <Check v-if="!saving" class="h-4 w-4" aria-hidden="true" />
          基于 v{{ latestVersion }} 保存为 v{{ nextVersion }}
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>
