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
  forceReadonly?: boolean | undefined
  elevated?: boolean | undefined
  showViewJourneyLink?: boolean | undefined
}

withDefaults(defineProps<Props>(), {
  initialNote: null,
  forceReadonly: false,
  elevated: true,
  showViewJourneyLink: false,
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  saved: [note: CollaborationNoteResponse]
  'view-journey': [journeyPublicId: string]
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

function handleViewJourney(journeyPublicId: string): void {
  emit('update:open', false)
  emit('view-journey', journeyPublicId)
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
        {{ entityType === 'CUSTOMER' ? '客户长期笔记' : '大单协作笔记' }}
      </DialogTitle>
      <CollaborationNoteSplitPane
        v-if="open && entityId"
        ref="paneRef"
        :entity-type="entityType"
        :entity-id="entityId"
        :initial-note="initialNote"
        :force-readonly="forceReadonly"
        :elevated="elevated"
        :show-view-journey-link="showViewJourneyLink"
        show-header
        @saved="emit('saved', $event)"
        @close="emit('update:open', false)"
        @view-journey="handleViewJourney"
      />
    </DialogContent>
  </Dialog>
</template>
