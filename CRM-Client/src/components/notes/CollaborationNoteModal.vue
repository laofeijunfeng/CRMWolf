<script setup lang="ts">
/**
 * CollaborationNoteModal.vue - 移动端全屏展开与审批只读下钻复用的协作笔记弹窗容器
 *
 * 复用 CollaborationNoteSplitPane，统一拦截未保存关闭（confirmDiscardChanges），保证移动端无横向溢出。
 */
import { ref } from 'vue'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import type {
  CollaborationNoteEntityType,
  CollaborationNoteResponse,
} from '@/api/collaborationNote'
import CollaborationNoteSplitPane from './CollaborationNoteSplitPane.vue'

interface Props {
  open: boolean
  entityType: CollaborationNoteEntityType
  entityId: string
  initialNote?: CollaborationNoteResponse | null | undefined
  initialShowHistory?: boolean | undefined
  forceReadonly?: boolean | undefined
  elevated?: boolean | undefined
}

withDefaults(defineProps<Props>(), {
  initialNote: null,
  initialShowHistory: false,
  forceReadonly: false,
  elevated: true,
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  saved: [note: CollaborationNoteResponse]
  updated: [note: CollaborationNoteResponse]
}>()

interface SplitPaneExpose {
  guardDiscard: (kind?: 'close' | 'leave') => Promise<boolean>
}

const paneRef = ref<SplitPaneExpose | null>(null)

async function handleOpenChange(nextOpen: boolean): Promise<void> {
  if (!nextOpen && paneRef.value) {
    const allowed = await paneRef.value.guardDiscard('close')
    if (!allowed) return
  }
  emit('update:open', nextOpen)
}
</script>

<template>
  <Dialog :open="open" @update:open="handleOpenChange">
    <DialogContent
      size="lg"
      :elevated="elevated === true"
      class="flex max-h-[88dvh] flex-col overflow-hidden p-0"
      data-testid="collab-note-modal"
    >
      <DialogTitle class="sr-only">
        客户长期笔记
      </DialogTitle>
      <CollaborationNoteSplitPane
        v-if="open && entityId"
        ref="paneRef"
        :entity-type="entityType"
        :entity-id="entityId"
        :initial-note="initialNote"
        :initial-show-history="initialShowHistory"
        :force-readonly="forceReadonly"
        :elevated="elevated"
        show-header
        @saved="emit('saved', $event)"
        @updated="emit('updated', $event)"
        @close="emit('update:open', false)"
      />
    </DialogContent>
  </Dialog>
</template>
