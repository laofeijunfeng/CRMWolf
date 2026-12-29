<script setup lang="ts">
/**
 * CollaborationNoteSplitPane.vue - 右栏「客户长期笔记」查看、人工微调、AI 重新提炼与历史快照面板
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import {
  AlertTriangle,
  ArrowLeft,
  Bold,
  Heading2,
  History,
  LayoutTemplate,
  List,
  ListChecks,
  Loader2,
  Lock,
  RefreshCw,
  RotateCcw,
  Sparkles,
} from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { Button } from '@/components/ui/button'
import {
  collaborationNoteApi,
  extractNoteConflictError,
  type CollaborationNoteConflictDetail,
  type CollaborationNoteEntityType,
  type CollaborationNoteResponse,
  type CollaborationNoteVersionDetailResponse,
  type CollaborationNoteVersionSummary,
} from '@/api/collaborationNote'
import { confirmDiscardChanges } from '@/utils/confirmDialog'
import { handleApiError } from '@/utils/errorHandler'
import CollaborationNoteHistoryPanel from './CollaborationNoteHistoryPanel.vue'
import NoteBlockEditor from './NoteBlockEditor.vue'
import NoteConflictMergeDialog from './NoteConflictMergeDialog.vue'
import { B2B_NOTE_TEMPLATES, type B2BNoteTemplateId } from './noteTemplates'
import {
  formatNoteContextStrip,
  formatNoteRefineFailedNotice,
  formatNoteRefiningNotice,
  formatNoteRelativeTime,
  formatNoteSourceVersionBadge,
  formatNoteStamp,
  formatNoteUpdatedTimeStamp,
  type NoteBlockType,
} from './noteFormat'

const POLL_INTERVAL_MS = 3000

interface Props {
  entityType: CollaborationNoteEntityType
  entityId: string
  initialNote?: CollaborationNoteResponse | null | undefined
  initialShowHistory?: boolean | undefined
  forceReadonly?: boolean | undefined
  elevated?: boolean | undefined
  showHeader?: boolean | undefined
  showViewJourneyLink?: boolean | undefined
}

const props = withDefaults(defineProps<Props>(), {
  initialNote: null,
  initialShowHistory: false,
  forceReadonly: false,
  elevated: false,
  showHeader: false,
  showViewJourneyLink: false,
})

const emit = defineEmits<{
  saved: [note: CollaborationNoteResponse]
  updated: [note: CollaborationNoteResponse]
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
const refiningSubmitting = ref(false)
const note = ref<CollaborationNoteResponse | null>(props.initialNote)
const loadedVersion = ref<number>(props.initialNote?.version ?? 0)

const draftTitle = ref('')
const draftContent = ref('')
const baselineTitle = ref('')
const baselineContent = ref('')

const showTemplateBar = ref(false)
const lastAppliedTemplate = ref<B2BNoteTemplateId | null>(null)
const activeBlockState = ref<{ type: NoteBlockType; bold: boolean }>({ type: 'paragraph', bold: false })

const conflictDetail = ref<CollaborationNoteConflictDetail | null>(null)
const mergeDialogOpen = ref(false)

const historyExpanded = ref(props.initialShowHistory === true)
const versionsLoading = ref(false)
const versionsError = ref<string | null>(null)
const versionItems = ref<CollaborationNoteVersionSummary[]>([])
const versionTotal = ref(0)
const versionCanRestore = ref(false)
const previewSnapshot = ref<CollaborationNoteVersionDetailResponse | null>(null)
const previewLoading = ref(false)
const restoringVersionPublicId = ref<string | null>(null)

const canEdit = computed(() => {
  if (props.forceReadonly || props.entityType === 'CONTRACT') return false
  return note.value?.available === true && note.value?.can_edit === true
})

const canRefine = computed(() => {
  if (props.forceReadonly || props.entityType === 'CONTRACT') return false
  return note.value?.available === true && note.value?.can_refine === true
})

const canRestore = computed(() => {
  if (props.forceReadonly || props.entityType === 'CONTRACT') return false
  return (
    note.value?.available === true
    && (note.value?.can_restore === true || versionCanRestore.value)
  )
})

const hasRefineContext = computed(() => note.value?.has_refine_context === true)

const isRefining = computed(() => {
  const status = note.value?.refine_status
  return refiningSubmitting.value || status === 'PENDING' || status === 'RUNNING'
})

const isRefineFailed = computed(() => note.value?.refine_status === 'FAILED')
const isPreviewingSnapshot = computed(() => previewSnapshot.value !== null)
const versionCount = computed(() => Math.max(note.value?.version_count ?? 0, versionTotal.value))
const showHistoryToggle = computed(
  () => note.value !== null && note.value.available && (versionCount.value > 0 || note.value.exists),
)

const isDirty = computed(() => {
  if (!canEdit.value) return false
  return (
    draftTitle.value.trim() !== baselineTitle.value.trim()
    || draftContent.value.trim() !== baselineContent.value.trim()
  )
})

const canSave = computed(() => {
  if (!canEdit.value || saving.value || isPreviewingSnapshot.value) return false
  return draftTitle.value.trim() !== '' || draftContent.value.trim() !== ''
})

const headerTitle = computed(() => {
  const scopeLabel = note.value?.scope_label
  if (scopeLabel !== undefined && scopeLabel !== '') return scopeLabel
  return '客户长期笔记'
})

const sharedScopeLabel = computed(() => note.value?.shared_scope_label ?? '')
const sourceVersionBadge = computed(() => formatNoteSourceVersionBadge(note.value))
const updatedTimeStamp = computed(() => formatNoteUpdatedTimeStamp(note.value?.updated_time))
const contextStripText = computed(() => formatNoteContextStrip(note.value?.context_summary))
const refiningNotice = computed(() => formatNoteRefiningNotice(note.value))
const refineFailedNotice = computed(() => formatNoteRefineFailedNotice(note.value))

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
  if (latest.last_source_type === 'AI_AUTO' || latest.last_source_type === 'AI_MANUAL') {
    return `AI 已在后台提炼出最新版 v${latest.version}，你的本地草稿已保留；请先对比合并后再保存。`
  }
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
let versionsRequestSeq = 0
let versionsAbortController: AbortController | null = null
let previewRequestSeq = 0
let pollTimer: number | null = null
let pollSeq = 0

function isAbortError(error: unknown): boolean {
  if (typeof error !== 'object' || error === null) return false
  const maybe = error as { name?: unknown; code?: unknown }
  return maybe.name === 'AbortError' || maybe.name === 'CanceledError' || maybe.code === 'ERR_CANCELED'
}

function clearPollTimer(): void {
  if (pollTimer !== null && typeof window !== 'undefined') {
    window.clearTimeout(pollTimer)
  }
  pollTimer = null
}

function resetDraftState(): void {
  note.value = null
  loadedVersion.value = 0
  draftTitle.value = ''
  draftContent.value = ''
  baselineTitle.value = ''
  baselineContent.value = ''
  conflictDetail.value = null
  mergeDialogOpen.value = false
  loadError.value = null
  previewSnapshot.value = null
  versionItems.value = []
  versionTotal.value = 0
  versionCanRestore.value = false
  versionsError.value = null
}

function hydrateDraft(source: CollaborationNoteResponse): void {
  note.value = source
  loadedVersion.value = source.version
  draftTitle.value = source.title
  draftContent.value = source.content
  baselineTitle.value = source.title
  baselineContent.value = source.content
  conflictDetail.value = null
  mergeDialogOpen.value = false
}

function applyRemoteNoteNonDestructively(resp: CollaborationNoteResponse): void {
  const currentNote = note.value
  const sameEntity =
    currentNote !== null
    && currentNote.entity_type === resp.entity_type
    && currentNote.entity_id === resp.entity_id
  if (sameEntity && resp.version < loadedVersion.value) {
    return
  }
  if (isDirty.value && sameEntity && currentNote !== null) {
    if (resp.version > loadedVersion.value) {
      conflictDetail.value = {
        code: 'NOTE_VERSION_CONFLICT',
        message:
          resp.last_source_type === 'AI_AUTO' || resp.last_source_type === 'AI_MANUAL'
            ? `AI 已在后台提炼出最新版 v${resp.version}，你的本地草稿已保留；请先对比合并后再保存。`
            : '检测到其他成员刚保存了更新版本，请先对比合并后再保存。',
        latest_note: resp,
      }
      note.value = {
        ...currentNote,
        refine_status: resp.refine_status,
        refine_trigger_reason: resp.refine_trigger_reason,
        refine_error: resp.refine_error,
        refine_updated_at: resp.refine_updated_at,
        version_count: resp.version_count,
        has_refine_context: resp.has_refine_context,
        context_summary: resp.context_summary,
      }
      if (historyExpanded.value) {
        void loadVersions()
      }
    } else {
      note.value = resp
    }
    emit('updated', resp)
    return
  }
  const prevVersion = loadedVersion.value
  hydrateDraft(resp)
  emit('updated', resp)
  if (sameEntity && resp.version > prevVersion && historyExpanded.value) {
    void loadVersions()
  }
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
    applyRemoteNoteNonDestructively(resp)
  } catch (error: unknown) {
    if (requestId !== loadRequestSeq || isAbortError(error)) return
    loadError.value = '加载客户长期笔记失败，请重试'
    handleApiError(error, '加载客户长期笔记')
  } finally {
    if (requestId === loadRequestSeq) {
      loading.value = false
    }
  }
}

function schedulePoll(): void {
  clearPollTimer()
  if (typeof window === 'undefined') return
  const status = note.value?.refine_status
  if ((status !== 'PENDING' && status !== 'RUNNING') || props.entityId === '') return
  const targetType = props.entityType
  const targetId = props.entityId
  const seq = ++pollSeq
  pollTimer = window.setTimeout(async () => {
    pollTimer = null
    if (seq !== pollSeq || props.entityType !== targetType || props.entityId !== targetId) return
    try {
      const resp = await collaborationNoteApi.get({
        entityType: targetType,
        entityId: targetId,
      })
      if (seq !== pollSeq || props.entityType !== targetType || props.entityId !== targetId) return
      applyRemoteNoteNonDestructively(resp)
      if (resp.refine_status === 'PENDING' || resp.refine_status === 'RUNNING') {
        schedulePoll()
      }
    } catch {
      if (
        seq === pollSeq
        && (note.value?.refine_status === 'PENDING' || note.value?.refine_status === 'RUNNING')
      ) {
        schedulePoll()
      }
    }
  }, POLL_INTERVAL_MS)
}

async function loadVersions(): Promise<void> {
  if (props.entityId === '') return
  const reqId = ++versionsRequestSeq
  versionsAbortController?.abort()
  const controller = new AbortController()
  versionsAbortController = controller
  versionsLoading.value = true
  versionsError.value = null
  try {
    const resp = await collaborationNoteApi.listVersions({
      entityType: props.entityType,
      entityId: props.entityId,
      signal: controller.signal,
    })
    if (reqId !== versionsRequestSeq) return
    versionItems.value = resp.items
    versionTotal.value = resp.total
    versionCanRestore.value = resp.can_restore
  } catch (error: unknown) {
    if (reqId !== versionsRequestSeq || isAbortError(error)) return
    versionsError.value = '加载历史版本失败'
  } finally {
    if (reqId === versionsRequestSeq) {
      versionsLoading.value = false
    }
  }
}

function toggleHistory(): void {
  historyExpanded.value = !historyExpanded.value
  if (historyExpanded.value) {
    void loadVersions()
  }
}

function openHistory(): void {
  historyExpanded.value = true
  void loadVersions()
}

async function handlePreviewVersion(version: CollaborationNoteVersionSummary): Promise<void> {
  if (props.entityId === '') return
  const reqId = ++previewRequestSeq
  previewLoading.value = true
  try {
    const detail = await collaborationNoteApi.getVersion({
      versionPublicId: version.public_id,
      entityType: props.entityType,
      entityId: props.entityId,
    })
    if (reqId !== previewRequestSeq) return
    previewSnapshot.value = detail
  } catch (error: unknown) {
    if (reqId !== previewRequestSeq) return
    handleApiError(error, '查看历史版本快照')
  } finally {
    if (reqId === previewRequestSeq) {
      previewLoading.value = false
    }
  }
}

function exitSnapshotPreview(): void {
  previewRequestSeq += 1
  previewLoading.value = false
  previewSnapshot.value = null
  void nextTick(resizeTitleInput)
}

async function handleRestoreVersion(
  version: Pick<CollaborationNoteVersionSummary, 'public_id' | 'version' | 'is_current'>,
): Promise<void> {
  if (!canRestore.value || version.is_current || restoringVersionPublicId.value !== null) return
  if (isDirty.value && !(await confirmDiscardChanges('leave'))) return
  loadRequestSeq += 1
  loadAbortController?.abort()
  loadAbortController = null
  restoringVersionPublicId.value = version.public_id
  try {
    const restored = await collaborationNoteApi.restoreVersion({
      versionPublicId: version.public_id,
      entity_type: props.entityType,
      entity_id: props.entityId,
      expected_version: loadedVersion.value,
    })
    previewSnapshot.value = null
    hydrateDraft(restored)
    toast.success(`已恢复至 v${version.version} 内容（当前版本 v${restored.version}）`)
    emit('saved', restored)
    emit('updated', restored)
    if (historyExpanded.value) {
      void loadVersions()
    }
  } catch (error: unknown) {
    const conflict = extractNoteConflictError(error)
    if (conflict !== null) {
      previewSnapshot.value = null
      conflictDetail.value = conflict
      mergeDialogOpen.value = false
      return
    }
    handleApiError(error, '恢复历史版本')
  } finally {
    restoringVersionPublicId.value = null
  }
}

async function handleRefine(): Promise<void> {
  if (!canRefine.value || !hasRefineContext.value || isRefining.value || props.entityId === '') return
  refiningSubmitting.value = true
  try {
    const updated = await collaborationNoteApi.refine({
      entity_type: props.entityType,
      entity_id: props.entityId,
    })
    applyRemoteNoteNonDestructively(updated)
  } catch (error: unknown) {
    handleApiError(error, '重新提炼客户长期笔记')
  } finally {
    refiningSubmitting.value = false
  }
}

watch(
  [(): CollaborationNoteEntityType => props.entityType, (): string => props.entityId],
  () => {
    pollSeq += 1
    clearPollTimer()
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
    if (historyExpanded.value) {
      void loadVersions()
    }
  },
  { immediate: true },
)

watch(
  () => props.initialShowHistory,
  (shouldShow) => {
    if (shouldShow === true) {
      openHistory()
    }
  },
)

watch(
  [
    (): string | undefined => note.value?.refine_status,
    (): CollaborationNoteEntityType => props.entityType,
    (): string => props.entityId,
  ],
  ([status]) => {
    pollSeq += 1
    if (status === 'PENDING' || status === 'RUNNING') {
      schedulePoll()
    } else {
      clearPollTimer()
    }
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
  pollSeq += 1
  clearPollTimer()
  loadAbortController?.abort()
  loadAbortController = null
  versionsAbortController?.abort()
  versionsAbortController = null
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
    toast.success(`客户长期笔记已保存（v${saved.version}）`)
    emit('saved', saved)
    emit('updated', saved)
    if (historyExpanded.value) {
      void loadVersions()
    }
    return true
  } catch (error: unknown) {
    const conflict = extractNoteConflictError(error)
    if (conflict !== null) {
      conflictDetail.value = conflict
      mergeDialogOpen.value = false
      return false
    }
    handleApiError(error, '保存客户长期笔记')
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
    expectedVersion: loadedVersion.value,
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
  if (!canEdit.value || isPreviewingSnapshot.value) return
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
  if (!canEdit.value || isPreviewingSnapshot.value || !editorRef.value) return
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

watch([draftTitle, canEdit, isPreviewingSnapshot], () => {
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
  sourceVersionBadge,
  updatedTimeStamp,
  canRefine,
  hasRefineContext,
  isRefining,
  showHistoryToggle,
  historyExpanded,
  isPreviewingSnapshot,
  versionCount,
  linkedJourneyPublicId,
  guardDiscard,
  handleSave,
  handleCancel,
  handleRefine,
  toggleHistory,
  openHistory,
  handleViewJourney,
  refresh: loadNote,
})
</script>

<template>
  <div class="flex min-h-0 min-w-0 flex-1 flex-col bg-card" data-testid="collab-note-split-pane">
    <!-- Optional self-contained header (mobile modal / standalone usage) -->
    <header
      v-if="showHeader"
      class="flex flex-none flex-wrap items-center justify-between gap-space-2 border-b border-hairline px-space-4 py-space-3 pr-12 sm:px-space-6"
    >
      <div class="flex min-w-0 flex-wrap items-center gap-space-2">
        <span class="text-body-strong font-semibold text-foreground">{{ headerTitle }}</span>
        <span
          class="inline-flex items-center rounded-pill px-space-2 py-0.5 text-caption font-medium tabular-nums"
          :class="canEdit ? 'bg-brand/10 text-brand' : 'bg-surface-inset text-muted-foreground'"
          data-testid="note-header-version-badge"
        >
          {{ sourceVersionBadge }}
        </span>
        <span v-if="updatedTimeStamp !== ''" class="text-caption text-muted-foreground tabular-nums">
          {{ updatedTimeStamp }}
        </span>
      </div>

      <div class="flex shrink-0 flex-wrap items-center gap-space-2">
        <Button
          v-if="showHistoryToggle"
          type="button"
          :variant="historyExpanded ? 'secondary' : 'outline'"
          size="sm"
          :class="historyExpanded ? 'border border-brand/40 bg-brand/10 text-brand' : ''"
          data-testid="note-history-toggle-btn"
          @click="toggleHistory"
        >
          <History class="h-3.5 w-3.5" aria-hidden="true" />
          历史版本
        </Button>

        <Button
          v-if="canRefine"
          type="button"
          variant="outline"
          size="sm"
          :loading="isRefining"
          :disabled="isRefining || !hasRefineContext"
          v-bind="!hasRefineContext ? { title: '暂无可提炼的跟进、旅程或讨论上下文' } : {}"
          data-testid="note-refine-btn"
          @click="handleRefine"
        >
          <Sparkles v-if="!isRefining" class="h-3.5 w-3.5" aria-hidden="true" />
          {{ isRefining ? '提炼中…' : '重新提炼' }}
        </Button>

        <template v-if="canEdit && !isPreviewingSnapshot">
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
            保存修改
          </Button>
        </template>
      </div>
    </header>

    <!-- Sub-header metadata strip + integrated formatting toolbar -->
    <div
      v-if="!loading && (loadError === null || loadError === '') && note !== null && note.available"
      class="flex flex-none flex-col gap-space-2 border-b border-hairline px-space-4 py-space-2 sm:px-space-6"
      data-testid="note-sub-header"
    >
      <div class="flex flex-wrap items-center justify-between gap-space-2">
        <span
          class="min-w-0 flex-1 text-caption text-muted-foreground"
          data-testid="note-context-strip"
        >
          {{ contextStripText }}
        </span>

        <div
          v-if="canEdit && !isPreviewingSnapshot"
          class="flex flex-wrap items-center gap-1.5"
          role="toolbar"
          aria-label="笔记排版工具栏"
        >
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
            <span>模板</span>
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
      </div>

      <div
        v-if="canEdit && !isPreviewingSnapshot && showTemplateBar"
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
      v-if="!canEdit && !isPreviewingSnapshot && !loading && (loadError === null || loadError === '') && note !== null"
      class="flex flex-none items-center gap-space-2 border-b border-hairline bg-surface-inset px-space-4 py-space-2 text-caption text-muted-foreground sm:px-space-6"
      data-testid="note-readonly-banner"
    >
      <Lock class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span>
        {{ forceReadonly ? '当前为只读查看模式，不可编辑、提炼或恢复版本。' : (note.readonly_reason ?? '当前账号仅支持只读查看客户长期笔记。') }}
      </span>
    </div>

    <!-- Snapshot preview banner -->
    <div
      v-if="previewSnapshot !== null"
      class="tone-surface flex flex-none flex-wrap items-center justify-between gap-space-2 border-b border-info/30 px-space-4 py-space-2 text-caption sm:px-space-6"
      data-tone="info"
      data-testid="note-snapshot-preview-banner"
    >
      <div class="flex min-w-0 flex-1 items-center gap-space-2 font-medium">
        <History class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        <span class="truncate">
          正在预览 v{{ previewSnapshot.version }} 历史快照（{{ previewSnapshot.source_label }} · {{ formatNoteRelativeTime(previewSnapshot.created_time) || previewSnapshot.created_time }}）
        </span>
      </div>
      <div class="flex shrink-0 items-center gap-space-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          class="bg-card"
          data-testid="note-snapshot-back-btn"
          @click="exitSnapshotPreview"
        >
          <ArrowLeft class="h-3.5 w-3.5" aria-hidden="true" />
          返回当前版
        </Button>
        <Button
          v-if="canRestore && !previewSnapshot.is_current"
          type="button"
          variant="default"
          size="sm"
          :loading="restoringVersionPublicId === previewSnapshot.public_id"
          :disabled="restoringVersionPublicId !== null"
          data-testid="note-snapshot-restore-btn"
          @click="handleRestoreVersion(previewSnapshot)"
        >
          <RotateCcw v-if="restoringVersionPublicId !== previewSnapshot.public_id" class="h-3.5 w-3.5" aria-hidden="true" />
          恢复此版本
        </Button>
      </div>
    </div>

    <!-- Refining background progress banner -->
    <div
      v-else-if="isRefining"
      class="tone-surface flex flex-none items-center gap-space-2 border-b border-info/30 px-space-4 py-space-2 text-caption sm:px-space-6"
      data-tone="info"
      data-testid="note-refining-banner"
    >
      <Loader2 class="h-3.5 w-3.5 shrink-0 animate-spin" aria-hidden="true" />
      <span class="leading-relaxed">{{ refiningNotice }}</span>
    </div>

    <!-- Non-blocking refine failed banner -->
    <div
      v-else-if="isRefineFailed"
      class="tone-surface flex flex-none flex-wrap items-center justify-between gap-space-2 border-b border-warning/35 px-space-4 py-space-2 text-caption sm:px-space-6"
      data-tone="warning"
      data-testid="note-refine-failed-banner"
    >
      <div class="flex min-w-0 flex-1 items-start gap-space-2">
        <AlertTriangle class="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        <span class="leading-relaxed">{{ refineFailedNotice }}</span>
      </div>
      <Button
        v-if="canRefine && hasRefineContext"
        type="button"
        variant="outline"
        size="sm"
        class="shrink-0 bg-card"
        :loading="refiningSubmitting"
        data-testid="note-refine-retry-btn"
        @click="handleRefine"
      >
        重试
      </Button>
    </div>

    <!-- Main scrollable body -->
    <div class="min-h-0 flex-1 overflow-y-auto px-space-4 py-space-4 sm:px-space-6 sm:py-space-6">
      <div v-if="loadError !== null && loadError !== ''" class="flex flex-col items-start gap-space-3 py-space-6">
        <p class="m-0 text-body text-muted-foreground">{{ loadError }}</p>
        <Button type="button" variant="outline" size="sm" @click="loadNote">
          <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
          重新加载
        </Button>
      </div>

      <div v-else-if="(loading && note === null) || previewLoading" class="py-space-6 text-body text-muted-foreground">
        {{ previewLoading ? '正在加载历史快照…' : '正在加载客户长期笔记…' }}
      </div>

      <div v-else-if="note !== null && !note.available" class="py-space-6 text-body text-muted-foreground">
        {{ note.unavailable_reason ?? '当前单据暂不可查看客户长期笔记' }}
      </div>

      <!-- Snapshot read-only preview body -->
      <div
        v-else-if="previewSnapshot !== null"
        class="flex min-w-0 flex-col gap-space-4"
        data-testid="note-snapshot-preview-body"
      >
        <h2 class="m-0 break-words text-title font-bold text-foreground">
          {{ previewSnapshot.title !== '' ? previewSnapshot.title : '客户长期笔记' }}
        </h2>
        <NoteBlockEditor
          :key="previewSnapshot.public_id"
          :model-value="previewSnapshot.content"
          readonly
        />
      </div>

      <div v-else-if="!canEdit && note !== null && !note.exists" class="flex flex-col gap-space-2 py-space-6">
        <p class="m-0 text-body font-medium text-foreground">
          还没有客户长期笔记
        </p>
        <p class="m-0 text-caption text-muted-foreground">
          当前账号为只读权限，待有编辑权的同事或系统自动提炼生成后可在此查阅。
        </p>
      </div>

      <div v-else class="flex min-w-0 flex-col gap-space-4">
        <textarea
          v-if="canEdit"
          ref="titleInputRef"
          v-model="draftTitle"
          rows="1"
          maxlength="200"
          placeholder="输入客户长期笔记标题（如：客户画像、决策链与合作偏好）"
          aria-label="客户长期笔记标题"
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
          placeholder="输入客户画像、决策链、核心需求、风险雷区或合作偏好，或点上方套用模板…"
          @active-block-change="activeBlockState = $event"
        />
      </div>
    </div>

    <!-- Bottom optimistic-lock conflict warning bar -->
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
        <div class="flex min-w-0 flex-1 items-start gap-space-2 text-caption font-medium leading-relaxed">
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

    <!-- Collapsible bottom history version snapshot tray -->
    <CollaborationNoteHistoryPanel
      :open="historyExpanded"
      :loading="versionsLoading"
      :error="versionsError"
      :versions="versionItems"
      :total="versionTotal"
      :can-restore="canRestore"
      :preview-version-public-id="previewSnapshot?.public_id ?? null"
      :restoring-version-public-id="restoringVersionPublicId"
      @close="historyExpanded = false"
      @retry="loadVersions"
      @preview="handlePreviewVersion"
      @restore="handleRestoreVersion"
    />

    <!-- Side-by-side compare & merge dialog -->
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
