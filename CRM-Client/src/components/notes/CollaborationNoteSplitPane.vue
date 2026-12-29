<script setup lang="ts">
/**
 * CollaborationNoteSplitPane.vue - 右栏协作笔记编辑与只读查看面板（对齐设计稿图 3）
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import {
  AlertTriangle,
  Bold,
  ExternalLink,
  Heading2,
  LayoutTemplate,
  List,
  ListChecks,
  Lock,
  RefreshCw,
} from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { Button } from '@/components/ui/button'
import {
  collaborationNoteApi,
  extractNoteConflictError,
  type CollaborationNoteConflictDetail,
  type CollaborationNoteEntityType,
  type CollaborationNoteResponse,
} from '@/api/collaborationNote'
import { confirmDiscardChanges } from '@/utils/confirmDialog'
import { handleApiError } from '@/utils/errorHandler'
import NoteBlockEditor from './NoteBlockEditor.vue'
import NoteConflictMergeDialog from './NoteConflictMergeDialog.vue'
import { B2B_NOTE_TEMPLATES, type B2BNoteTemplateId } from './noteTemplates'
import { formatNoteRelativeTime, formatNoteStamp, type NoteBlockType } from './noteFormat'

interface Props {
  entityType: CollaborationNoteEntityType
  entityId: string
  initialNote?: CollaborationNoteResponse | null | undefined
  forceReadonly?: boolean | undefined
  elevated?: boolean | undefined
  showHeader?: boolean | undefined
  showViewJourneyLink?: boolean | undefined
}

const props = withDefaults(defineProps<Props>(), {
  initialNote: null,
  forceReadonly: false,
  elevated: false,
  showHeader: false,
  showViewJourneyLink: false,
})

const emit = defineEmits<{
  saved: [note: CollaborationNoteResponse]
  close: []
  'view-journey': [journeyPublicId: string]
  'dirty-change': [dirty: boolean]
}>()

interface BlockEditorExpose {
  toggleBlockType: (targetType: Exclude<NoteBlockType, 'paragraph'>) => Promise<void>
  toggleBold: () => Promise<void>
  appendTemplateMarkdown: (markdown: string) => Promise<void>
  focusEnd: () => Promise<void>
}

const editorRef = ref<BlockEditorExpose | null>(null)
const titleInputRef = ref<HTMLTextAreaElement | null>(null)
const titleComposing = ref(false)
const loading = ref(false)
const loadError = ref<string | null>(null)
const saving = ref(false)
const note = ref<CollaborationNoteResponse | null>(props.initialNote)

const draftTitle = ref('')
const draftContent = ref('')
const baselineTitle = ref('')
const baselineContent = ref('')

const showTemplateBar = ref(typeof window === 'undefined' ? true : window.innerWidth >= 640)
const lastAppliedTemplate = ref<B2BNoteTemplateId | null>(null)
const activeBlockState = ref<{ type: NoteBlockType; bold: boolean }>({ type: 'paragraph', bold: false })

const conflictDetail = ref<CollaborationNoteConflictDetail | null>(null)
const mergeDialogOpen = ref(false)

const canEdit = computed(() => {
  if (props.forceReadonly || props.entityType === 'CONTRACT') return false
  return note.value?.available === true && note.value?.can_edit === true
})

const isDirty = computed(() => {
  if (!canEdit.value) return false
  return (
    draftTitle.value.trim() !== baselineTitle.value.trim()
    || draftContent.value.trim() !== baselineContent.value.trim()
  )
})

const canSave = computed(() => {
  if (!canEdit.value || saving.value) return false
  return draftTitle.value.trim() !== '' || draftContent.value.trim() !== ''
})

const headerTitle = computed(() => {
  const scopeLabel = note.value?.scope_label
  if (scopeLabel !== undefined && scopeLabel !== '') return scopeLabel
  return props.entityType === 'CUSTOMER' ? '客户长期笔记' : '大单协作笔记'
})

const sharedScopeLabel = computed(() => note.value?.shared_scope_label ?? '')

const versionStamp = computed(() => {
  if (note.value === null || !note.value.exists) return '尚未保存'
  const stamp = formatNoteStamp(
    note.value.updated_by?.name,
    note.value.updated_by?.role_label,
    note.value.updated_time,
    'header',
  )
  return `v${note.value.version} · ${stamp}`
})

const conflictBannerText = computed(() => {
  const detail = conflictDetail.value
  if (!detail) return ''
  const latest = detail.latest_note
  const name = latest.updated_by?.name ?? ''
  const rel = formatNoteRelativeTime(latest.updated_time)
  if (name !== '' && rel !== '') {
    const timing = rel === '刚刚' ? '刚刚保存了' : ` ${rel}刚保存了`
    return `检测到${name}${timing} v${latest.version}，直接保存可能覆盖他的修改；请先对比合并后再保存。`
  }
  return detail.message
})

const linkedJourneyPublicId = computed(() => note.value?.deal_journey_public_id ?? null)

let loadRequestSeq = 0
let loadAbortController: AbortController | null = null

function isAbortError(error: unknown): boolean {
  if (typeof error !== 'object' || error === null) return false
  const maybe = error as { name?: unknown; code?: unknown }
  return maybe.name === 'AbortError' || maybe.name === 'CanceledError' || maybe.code === 'ERR_CANCELED'
}

function resetDraftState(): void {
  note.value = null
  draftTitle.value = ''
  draftContent.value = ''
  baselineTitle.value = ''
  baselineContent.value = ''
  conflictDetail.value = null
  mergeDialogOpen.value = false
  loadError.value = null
}

function hydrateDraft(source: CollaborationNoteResponse): void {
  note.value = source
  draftTitle.value = source.title
  draftContent.value = source.content
  baselineTitle.value = source.title
  baselineContent.value = source.content
  conflictDetail.value = null
  mergeDialogOpen.value = false
}

async function loadNote(): Promise<void> {
  if (props.entityId === '') return
  const requestId = ++loadRequestSeq
  loadAbortController?.abort()
  const controller = new AbortController()
  loadAbortController = controller
  loading.value = true
  loadError.value = null
  try {
    const resp = await collaborationNoteApi.get({
      entityType: props.entityType,
      entityId: props.entityId,
      signal: controller.signal,
    })
    if (requestId !== loadRequestSeq) return
    const currentNote = note.value
    const sameEntity =
      currentNote !== null
      && currentNote.entity_type === resp.entity_type
      && currentNote.entity_id === resp.entity_id
    if (sameEntity && currentNote !== null && resp.version < currentNote.version) {
      // Never let a stale in-flight GET revert a newer saved version (F-9).
      return
    }
    if (isDirty.value && sameEntity && currentNote !== null) {
      // Preserve in-progress user edits while background revalidation settles (F-3).
      if (resp.version > currentNote.version) {
        conflictDetail.value = {
          code: 'NOTE_VERSION_CONFLICT',
          message: '检测到其他成员刚保存了更新版本，请先对比合并后再保存。',
          latest_note: resp,
        }
      } else {
        note.value = resp
      }
      return
    }
    hydrateDraft(resp)
  } catch (error: unknown) {
    if (requestId !== loadRequestSeq || isAbortError(error)) return
    loadError.value = '加载协作笔记失败，请重试'
    handleApiError(error, '加载协作笔记')
  } finally {
    if (requestId === loadRequestSeq) {
      loading.value = false
    }
  }
}

watch(
  [(): CollaborationNoteEntityType => props.entityType, (): string => props.entityId],
  () => {
    if (
      props.initialNote !== null
      && props.initialNote.entity_type === props.entityType
      && props.initialNote.entity_id === props.entityId
    ) {
      hydrateDraft(props.initialNote)
    } else {
      resetDraftState()
    }
    void loadNote()
  },
  { immediate: true },
)

watch(isDirty, (dirty) => {
  emit('dirty-change', dirty)
})

function handleBeforeUnload(event: BeforeUnloadEvent): void {
  if (!isDirty.value) return
  event.preventDefault()
  event.returnValue = ''
}

if (typeof window !== 'undefined') {
  window.addEventListener('beforeunload', handleBeforeUnload)
}

onBeforeUnmount(() => {
  loadAbortController?.abort()
  loadAbortController = null
  if (typeof window !== 'undefined') {
    window.removeEventListener('beforeunload', handleBeforeUnload)
  }
})

try {
  onBeforeRouteLeave(async () => {
    if (!isDirty.value) return true
    return await confirmDiscardChanges('leave')
  })
} catch {
  // Mounted outside Vue Router context
}

async function guardDiscard(kind: 'close' | 'leave' = 'close'): Promise<boolean> {
  if (!isDirty.value) return true
  return await confirmDiscardChanges(kind)
}

async function handleCancel(): Promise<void> {
  if (!(await guardDiscard('close'))) return
  draftTitle.value = baselineTitle.value
  draftContent.value = baselineContent.value
  conflictDetail.value = null
  mergeDialogOpen.value = false
  emit('close')
}

async function submitSave(payload: {
  title: string
  content: string
  expectedVersion: number
}): Promise<boolean> {
  if (!canEdit.value) return false
  // Invalidate any earlier in-flight background GET so it cannot overwrite the saved version (F-9/F-10).
  loadRequestSeq += 1
  loadAbortController?.abort()
  loadAbortController = null
  loading.value = false
  saving.value = true
  try {
    const saved = await collaborationNoteApi.save({
      entity_type: props.entityType,
      entity_id: props.entityId,
      title: payload.title,
      content: payload.content,
      expected_version: payload.expectedVersion,
    })
    hydrateDraft(saved)
    toast.success(`协作笔记已保存（v${saved.version}）`)
    emit('saved', saved)
    return true
  } catch (error: unknown) {
    const conflict = extractNoteConflictError(error)
    if (conflict !== null) {
      conflictDetail.value = conflict
      mergeDialogOpen.value = false
      return false
    }
    handleApiError(error, '保存协作笔记')
    return false
  } finally {
    saving.value = false
  }
}

async function handleSave(): Promise<void> {
  if (!canSave.value) return
  await submitSave({
    title: draftTitle.value.trim(),
    content: draftContent.value,
    expectedVersion: note.value?.version ?? 0,
  })
}

async function handleConfirmMerge(payload: {
  title: string
  content: string
  expectedVersion: number
}): Promise<void> {
  draftTitle.value = payload.title
  draftContent.value = payload.content
  await submitSave(payload)
}

async function handleApplyTemplate(templateId: B2BNoteTemplateId): Promise<void> {
  if (!canEdit.value) return
  const template = B2B_NOTE_TEMPLATES.find((item) => item.id === templateId)
  if (!template) return
  lastAppliedTemplate.value = templateId
  if (draftTitle.value.trim() === '') {
    draftTitle.value = template.defaultTitle
  }
  if (editorRef.value) {
    await editorRef.value.appendTemplateMarkdown(template.markdown)
  } else {
    const trimmed = draftContent.value.trimEnd()
    draftContent.value = trimmed === '' ? template.markdown : `${trimmed}\n\n${template.markdown}`
  }
}

async function handleToolbarFormat(action: 'heading' | 'bold' | 'bullet' | 'checklist'): Promise<void> {
  if (!canEdit.value || !editorRef.value) return
  if (action === 'bold') {
    await editorRef.value.toggleBold()
  } else {
    await editorRef.value.toggleBlockType(action)
  }
}

async function handleViewJourney(): Promise<void> {
  const jid = linkedJourneyPublicId.value
  if (jid === null || jid === '') return
  if (!(await guardDiscard('leave'))) return
  emit('view-journey', jid)
}

function resizeTitleInput(): void {
  const el = titleInputRef.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${el.scrollHeight}px`
}

function handleTitleInput(event: Event): void {
  const target = event.target as HTMLTextAreaElement | null
  if (!target) return
  if (!titleComposing.value) {
    const cleaned = target.value.replace(/[\r\n]+/g, ' ')
    if (cleaned !== draftTitle.value) {
      draftTitle.value = cleaned
    }
  }
  resizeTitleInput()
}

function handleTitleCompositionEnd(event: Event): void {
  titleComposing.value = false
  handleTitleInput(event)
}

function handleTitleEnter(event: KeyboardEvent): void {
  if (titleComposing.value || event.isComposing || event.keyCode === 229) return
  event.preventDefault()
  void editorRef.value?.focusEnd()
}

watch([draftTitle, canEdit], () => {
  void nextTick(resizeTitleInput)
})

onMounted(() => {
  void nextTick(resizeTitleInput)
})

defineExpose({
  isDirty,
  canEdit,
  canSave,
  saving,
  headerTitle,
  sharedScopeLabel,
  versionStamp,
  linkedJourneyPublicId,
  guardDiscard,
  handleSave,
  handleCancel,
  handleViewJourney,
  refresh: loadNote,
})
</script>

<template>
  <div class="flex flex-1 min-h-0 min-w-0 flex-col bg-card" data-testid="collab-note-split-pane">
    <!-- Optional self-contained header (mobile modal / standalone usage) -->
    <header
      v-if="showHeader"
      class="flex flex-none flex-wrap items-center justify-between gap-space-2 border-b border-hairline px-space-4 py-space-3 pr-12 sm:px-space-6"
    >
      <div class="flex min-w-0 flex-wrap items-center gap-space-2">
        <span class="text-body-strong font-semibold text-foreground">{{ headerTitle }}</span>
        <span
          v-if="sharedScopeLabel !== ''"
          class="inline-flex items-center rounded-sm px-space-2 py-0.5 text-caption font-medium"
          :class="canEdit ? 'bg-brand/10 text-brand' : 'bg-surface-inset text-muted-foreground'"
        >
          {{ sharedScopeLabel }}
        </span>
        <span class="text-caption text-muted-foreground tabular-nums">{{ versionStamp }}</span>
      </div>

      <div class="flex shrink-0 items-center gap-space-2">
        <Button
          v-if="showViewJourneyLink && linkedJourneyPublicId !== null && linkedJourneyPublicId !== ''"
          type="button"
          variant="ghost"
          size="sm"
          data-testid="note-view-journey-btn"
          @click="handleViewJourney"
        >
          <ExternalLink class="h-3.5 w-3.5" aria-hidden="true" />
          查看所属旅程
        </Button>
        <template v-if="canEdit">
          <Button
            type="button"
            variant="outline"
            size="sm"
            :disabled="saving"
            data-testid="note-cancel-btn"
            @click="handleCancel"
          >
            取消
          </Button>
          <Button
            type="button"
            variant="default"
            size="sm"
            :loading="saving"
            :disabled="!canSave"
            data-testid="note-save-btn"
            @click="handleSave"
          >
            保存笔记
          </Button>
        </template>
      </div>
    </header>

    <!-- Toolbar & 4 B2B preset templates (only shown when editable) -->
    <div
      v-if="canEdit"
      class="flex flex-none flex-col gap-space-2 border-b border-hairline px-space-4 py-space-3 sm:px-space-6"
    >
      <div class="flex flex-wrap items-center justify-between gap-space-2" role="toolbar" aria-label="笔记排版工具栏">
        <div class="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            class="inline-flex h-control-sm items-center gap-1 rounded-md border px-control-sm text-control-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1"
            :class="
              showTemplateBar
                ? 'border-brand/40 bg-brand/10 text-brand'
                : 'border-hairline bg-card text-foreground hover:bg-wash-hover'
            "
            :aria-pressed="showTemplateBar"
            data-testid="note-toolbar-templates"
            @click="showTemplateBar = !showTemplateBar"
          >
            <LayoutTemplate class="h-3.5 w-3.5" aria-hidden="true" />
            <span>预置模板</span>
          </button>

          <button
            type="button"
            class="inline-flex h-control-sm items-center gap-1 rounded-md border px-control-sm text-control-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1"
            :class="
              activeBlockState.type === 'heading'
                ? 'border-brand/40 bg-brand/10 text-brand'
                : 'border-hairline bg-card text-foreground hover:bg-wash-hover'
            "
            :aria-pressed="activeBlockState.type === 'heading'"
            data-testid="note-toolbar-heading"
            @click="handleToolbarFormat('heading')"
          >
            <Heading2 class="h-3.5 w-3.5" aria-hidden="true" />
            <span>标题</span>
          </button>

          <button
            type="button"
            class="inline-flex h-control-sm items-center gap-1 rounded-md border px-control-sm text-control-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1"
            :class="
              activeBlockState.bold
                ? 'border-brand/40 bg-brand/10 text-brand'
                : 'border-hairline bg-card text-foreground hover:bg-wash-hover'
            "
            :aria-pressed="activeBlockState.bold"
            aria-label="加粗"
            data-testid="note-toolbar-bold"
            @click="handleToolbarFormat('bold')"
          >
            <Bold class="h-3.5 w-3.5" aria-hidden="true" />
            <span>加粗</span>
          </button>

          <button
            type="button"
            class="inline-flex h-control-sm items-center gap-1 rounded-md border px-control-sm text-control-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1"
            :class="
              activeBlockState.type === 'bullet'
                ? 'border-brand/40 bg-brand/10 text-brand'
                : 'border-hairline bg-card text-foreground hover:bg-wash-hover'
            "
            :aria-pressed="activeBlockState.type === 'bullet'"
            data-testid="note-toolbar-bullet"
            @click="handleToolbarFormat('bullet')"
          >
            <List class="h-3.5 w-3.5" aria-hidden="true" />
            <span>列表</span>
          </button>

          <button
            type="button"
            class="inline-flex h-control-sm items-center gap-1 rounded-md border px-control-sm text-control-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1"
            :class="
              activeBlockState.type === 'checklist'
                ? 'border-brand/40 bg-brand/10 text-brand'
                : 'border-hairline bg-card text-foreground hover:bg-wash-hover'
            "
            :aria-pressed="activeBlockState.type === 'checklist'"
            data-testid="note-toolbar-checklist"
            @click="handleToolbarFormat('checklist')"
          >
            <ListChecks class="h-3.5 w-3.5" aria-hidden="true" />
            <span>清单</span>
          </button>
        </div>

        <span class="text-caption text-muted-foreground">仅团队内部协作 · 离开未保存自动提醒</span>
      </div>

      <div
        v-if="showTemplateBar"
        class="flex flex-wrap items-center gap-space-2"
        data-testid="note-template-bar"
      >
        <span class="shrink-0 text-caption text-muted-foreground">套用模板：</span>
        <div class="flex flex-wrap items-center gap-1.5">
          <button
            v-for="tpl in B2B_NOTE_TEMPLATES"
            :key="tpl.id"
            type="button"
            class="inline-flex h-control-sm items-center rounded-pill border px-space-3 text-caption font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1"
            :class="
              lastAppliedTemplate === tpl.id
                ? 'border-brand/40 bg-brand/10 text-brand'
                : 'border-hairline bg-surface-inset text-foreground hover:border-brand/40 hover:text-brand'
            "
            :data-testid="`note-template-${tpl.id}`"
            @click="handleApplyTemplate(tpl.id)"
          >
            {{ tpl.label }}
          </button>
        </div>
      </div>
    </div>

    <!-- Read-only notice bar -->
    <div
      v-else-if="!loading && (loadError === null || loadError === '') && note !== null"
      class="flex flex-none items-center gap-space-2 border-b border-hairline bg-surface-inset px-space-4 py-space-2 text-caption text-muted-foreground sm:px-space-6"
      data-testid="note-readonly-banner"
    >
      <Lock class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span>
        {{ forceReadonly ? '当前为只读查看模式，不可编辑或保存。' : (note.readonly_reason ?? '当前账号仅支持只读查看此协作笔记。') }}
      </span>
    </div>

    <!-- Main scrollable body -->
    <div class="flex-1 min-h-0 overflow-y-auto px-space-4 py-space-4 sm:px-space-6 sm:py-space-6">
      <div v-if="loadError !== null && loadError !== ''" class="flex flex-col items-start gap-space-3 py-space-6">
        <p class="m-0 text-body text-muted-foreground">{{ loadError }}</p>
        <Button type="button" variant="outline" size="sm" @click="loadNote">
          <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
          重新加载
        </Button>
      </div>

      <div v-else-if="loading && note === null" class="py-space-6 text-body text-muted-foreground">
        正在加载协作笔记…
      </div>

      <div v-else-if="note !== null && !note.available" class="py-space-6 text-body text-muted-foreground">
        {{ note.unavailable_reason ?? '当前单据暂不可使用协作笔记' }}
      </div>

      <div v-else-if="!canEdit && note !== null && !note.exists" class="flex flex-col gap-space-2 py-space-6">
        <p class="m-0 text-body font-medium text-foreground">
          {{ entityType === 'CONTRACT' ? '所属业务旅程还没有大单协作笔记' : '还没有编写协作笔记' }}
        </p>
        <p class="m-0 text-caption text-muted-foreground">
          {{ entityType === 'CONTRACT' ? '待销售或售前在对应业务旅程或商机补充后，此处将实时只读同步。' : '当前账号为只读权限，待有编辑权的同事补充后可在此查阅。' }}
        </p>
      </div>

      <div v-else class="flex min-w-0 flex-col gap-space-4">
        <textarea
          v-if="canEdit"
          ref="titleInputRef"
          v-model="draftTitle"
          rows="1"
          maxlength="200"
          :placeholder="entityType === 'CUSTOMER' ? '输入客户长期笔记标题（如：采购偏好与合作注意事项）' : '输入大单协作笔记标题（如：竞争攻防与信创交付底线）'"
          aria-label="协作笔记标题"
          class="w-full resize-none overflow-hidden border-0 bg-transparent p-0 text-title font-bold leading-snug text-foreground outline-none placeholder:font-medium placeholder:text-muted-foreground"
          data-testid="note-title-input"
          @input="handleTitleInput"
          @compositionstart="titleComposing = true"
          @compositionend="handleTitleCompositionEnd"
          @keydown.enter="handleTitleEnter"
        />
        <h2 v-else class="m-0 break-words text-title font-bold text-foreground">
          {{ note !== null && note.title !== '' ? note.title : headerTitle }}
        </h2>

        <NoteBlockEditor
          ref="editorRef"
          v-model="draftContent"
          :readonly="!canEdit"
          @active-block-change="activeBlockState = $event"
        />
      </div>
    </div>

    <!-- Bottom optimistic-lock conflict warning bar (Mockup 03 bottom amber bar) -->
    <footer
      v-if="conflictDetail !== null"
      class="flex-none border-t border-hairline bg-card px-space-4 py-space-3 sm:px-space-6"
      role="alert"
      data-testid="note-conflict-banner"
    >
      <div
        class="tone-surface flex flex-wrap items-center justify-between gap-space-3 rounded-lg border border-warning/35 px-space-4 py-space-3"
        data-tone="warning"
      >
        <div class="flex flex-1 min-w-0 items-start gap-space-2 text-caption font-medium leading-relaxed">
          <AlertTriangle class="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{{ conflictBannerText }}</span>
        </div>
        <Button
          type="button"
          variant="outline"
          size="sm"
          class="shrink-0 bg-card"
          data-testid="note-conflict-compare-btn"
          @click="mergeDialogOpen = true"
        >
          查看 v{{ conflictDetail.latest_note.version }} 对比
        </Button>
      </div>
    </footer>

    <!-- Q2=A Side-by-side compare & merge dialog -->
    <NoteConflictMergeDialog
      :open="mergeDialogOpen"
      :elevated="elevated"
      :saving="saving"
      :latest-note="conflictDetail?.latest_note ?? null"
      :my-draft-title="draftTitle"
      :my-draft-content="draftContent"
      @update:open="mergeDialogOpen = $event"
      @confirm-merge="handleConfirmMerge"
    />
  </div>
</template>
