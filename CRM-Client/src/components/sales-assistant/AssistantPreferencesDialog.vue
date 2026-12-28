<script setup lang="ts">
import { computed, nextTick, ref, useId, watch } from 'vue'
import { ChevronDown, Plus, X } from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { assistantSettingsApi } from '@/api/assistantSettings'
import type {
  AmbiguityTerm,
  AssistantPreferenceView,
  ConventionKind,
  ConventionView,
  FeedbackSharing
} from '@/schemas/assistantSettings'
import { listMyMetricRequests } from '@/api/assistantMetricRequests'
import type { MetricRequestStatus, MetricRequestView } from '@/schemas/assistantMetricRequest'
import { assistantApiErrorDetail, assistantApiErrorStatus } from '@/components/sales-assistant/assistantApiError'
import { InputField, SelectField, StatusBadge, TextareaField } from '@/components/crmwolf'
import { Button } from '@/components/ui/button'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle
} from '@/components/ui/dialog'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { confirmDelete, confirmDiscardChanges } from '@/utils/confirmDialog'
import { formatLocalDate } from '@/utils/format'

type LoadState = 'idle' | 'loading' | 'ready' | 'error'
type ConventionStatusKey = 'active' | 'inactive' | 'pending'

interface MeaningRow {
  /** 行的稳定标识：换说法时 key 会变，不能用 key 做 v-for 的 key。 */
  id: string
  ambiguity_key: string
  value: string
}

interface ConventionEditorBase {
  kind: ConventionKind
  title: string
  body: string
}

type ConventionEditor = ConventionEditorBase & (
  | { mode: 'create' }
  | { mode: 'edit'; publicId: string; version: number; baselineTitle: string; baselineBody: string }
)

const props = defineProps<{
  open: boolean
  canManageConventions: boolean
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  changed: []
}>()

const ROLE_MAX_LENGTH = 500
const STYLE_MAX_LENGTH = 500
const MEANINGS_MAX_ROWS = 10
const CONVENTION_TITLE_MAX_LENGTH = 100
const CONVENTION_BODY_MAX_LENGTH = 100_000
const KIND_LABELS: Readonly<Record<ConventionKind, string>> = { guidance: '指导', knowledge: '知识' }
const CONVENTION_STATUS_LABELS: Readonly<Record<ConventionStatusKey, string>> = {
  active: '生效中',
  inactive: '已关闭',
  pending: '草稿'
}
const FEEDBACK_SHARING_OPTIONS: readonly { value: FeedbackSharing; label: string }[] = [
  { value: 'always', label: '总是分享' },
  { value: 'ask', label: '每次问我' },
  { value: 'never', label: '不分享' }
]
const PREFERENCE_LOAD_FAILED = '偏好加载失败'
const CONVENTION_LOAD_FAILED = '团队约定加载失败'
const PREFERENCE_SAVE_FAILED = '偏好保存失败，请稍后重试'
const DRAFT_SAVE_FAILED = '草稿保存失败，请稍后重试'
const PUBLISH_FAILED = '发布失败，请稍后重试'
const CONVENTION_UPDATE_FAILED = '约定更新失败，请稍后重试'
const MEANINGS_INCOMPLETE = '每条说法都要选好默认含义；不需要的请删掉'

const labelIdPrefix = useId()
const ROLE_FIELD_ID = `${labelIdPrefix}-role`
const STYLE_FIELD_ID = `${labelIdPrefix}-style`
const MEANINGS_LABEL_ID = `${labelIdPrefix}-meanings`
const PREFERENCE_ERROR_ID = `${labelIdPrefix}-preference-error`
const EDITOR_TITLE_FIELD_ID = `${labelIdPrefix}-editor-title`
const EDITOR_BODY_FIELD_ID = `${labelIdPrefix}-editor-body`
const EDITOR_ERROR_ID = `${labelIdPrefix}-editor-error`
const meaningValueFieldId = (index: number): string => `${MEANINGS_LABEL_ID}-value-${index}`

// ===== 我的偏好 =====
const preferencesState = ref<LoadState>('idle')
const termsState = ref<LoadState>('idle')
const terms = ref<AmbiguityTerm[]>([])
const roleText = ref('')
const answerStyleText = ref('')
const meanings = ref<MeaningRow[]>([])
const feedbackSharing = ref<FeedbackSharing>('ask')
const savedSnapshot = ref('')
const saving = ref(false)
const meaningsError = ref('')
const preferenceError = ref('')

// ===== 团队约定 =====
const conventionsState = ref<LoadState>('idle')
const conventions = ref<ConventionView[]>([])
const activeTab = ref<ConventionKind>('guidance')
const editor = ref<ConventionEditor | null>(null)
const editorTitleError = ref('')
const editorBodyError = ref('')
const editorError = ref('')
const editorBusy = ref<'save' | 'publish' | null>(null)
const busyConventionId = ref<string | null>(null)
const conventionError = ref<{ publicId: string; message: string } | null>(null)

// ===== 我的口径申请 =====
const metricRequestsState = ref<LoadState>('idle')
const metricRequests = ref<MetricRequestView[]>([])
const METRIC_REQUEST_LOAD_FAILED = '口径申请加载失败'
/** 申请状态映射到通用状态域：待处理 = pending、已生效 = success、未通过 = danger、已停用 = inactive。 */
const METRIC_REQUEST_STATUS: Readonly<Record<MetricRequestStatus, { tone: string; label: string }>> = {
  PENDING: { tone: 'pending', label: '待处理' },
  APPROVED: { tone: 'success', label: '已生效' },
  REJECTED: { tone: 'danger', label: '未通过' },
  RETIRED: { tone: 'inactive', label: '已停用' }
}

const closeGuardPending = ref(false)
let meaningRowSeq = 0
let preferenceRequestSeq = 0
let conventionRequestSeq = 0
let metricRequestSeq = 0

const preferencesLoading = computed(() => (
  preferencesState.value === 'loading' || termsState.value === 'loading'
))
const preferencesFailed = computed(() => (
  preferencesState.value === 'error' || termsState.value === 'error'
))

/** The editor and its error line are created in the same tick as the focus call: wait for the DOM. */
const focusById = (id: string): Promise<void> => nextTick(() => { document.getElementById(id)?.focus() })

// ===== 我的偏好：草稿 =====
const snapshot = (): string => JSON.stringify([roleText.value, answerStyleText.value, meanings.value, feedbackSharing.value])

function isRegisteredMeaning(row: MeaningRow): boolean {
  return terms.value.some(term => (
    term.key === row.ambiguity_key && term.candidates.some(candidate => candidate.value === row.value)
  ))
}

const applyPreferenceView = (view: AssistantPreferenceView): void => {
  roleText.value = view.role_text
  answerStyleText.value = view.answer_style_text
  // 登记表里已经下线的说法不再可编辑，也不应继续保存。
  meanings.value = view.default_meanings
    .filter(meaning => isRegisteredMeaning({ id: '', ambiguity_key: meaning.ambiguity_key, value: meaning.value }))
    .map(meaning => ({ id: `saved-${meaningRowSeq++}`, ambiguity_key: meaning.ambiguity_key, value: meaning.value }))
  feedbackSharing.value = view.feedback_sharing
  savedSnapshot.value = snapshot()
}

const preferenceDirty = computed(() => snapshot() !== savedSnapshot.value)

/** 每行带上它可选的说法和候选：同一个说法只出现一次，已被别的行选走的不再可选。 */
const meaningRows = computed(() => meanings.value.map((row, index) => ({
  ...row,
  availableTerms: terms.value.filter(term => (
    term.key === row.ambiguity_key
    || !meanings.value.some((other, otherIndex) => otherIndex !== index && other.ambiguity_key === term.key)
  )),
  candidates: terms.value.find(term => term.key === row.ambiguity_key)?.candidates ?? []
})))

const canAddMeaning = computed(() => (
  terms.value.length > 0 && meanings.value.length < Math.min(MEANINGS_MAX_ROWS, terms.value.length)
))

const addMeaning = (): void => {
  if (!canAddMeaning.value) return
  meaningsError.value = ''
  meanings.value = [...meanings.value, { id: `new-${meaningRowSeq++}`, ambiguity_key: '', value: '' }]
}

const removeMeaning = (index: number): void => {
  meaningsError.value = ''
  meanings.value = meanings.value.filter((_, rowIndex) => rowIndex !== index)
}

/** 换说法后含义清空：不同说法的候选不能通用。 */
const setMeaningTerm = (index: number, value: unknown): void => {
  if (typeof value !== 'string') return
  meaningsError.value = ''
  meanings.value = meanings.value.map((row, rowIndex) => (
    rowIndex === index ? { ...row, ambiguity_key: value, value: '' } : row
  ))
}

const setMeaningValue = (index: number, value: unknown): void => {
  if (typeof value !== 'string') return
  meaningsError.value = ''
  meanings.value = meanings.value.map((row, rowIndex) => (rowIndex === index ? { ...row, value } : row))
}

const setFeedbackSharing = (value: unknown): void => {
  const option = FEEDBACK_SHARING_OPTIONS.find(item => item.value === value)
  if (option !== undefined) feedbackSharing.value = option.value
}

const loadPreferences = async (): Promise<void> => {
  const seq = ++preferenceRequestSeq
  preferencesState.value = 'loading'
  termsState.value = 'loading'
  const [preferenceResult, termResult] = await Promise.allSettled([
    assistantSettingsApi.getPreferences(),
    assistantSettingsApi.listAmbiguityTerms()
  ])
  if (seq !== preferenceRequestSeq) return
  if (termResult.status === 'fulfilled') {
    terms.value = termResult.value
    termsState.value = 'ready'
  } else {
    termsState.value = 'error'
  }
  if (preferenceResult.status === 'fulfilled') {
    applyPreferenceView(preferenceResult.value)
    preferencesState.value = 'ready'
  } else {
    preferencesState.value = 'error'
  }
}

const savePreferences = async (): Promise<void> => {
  if (saving.value) return
  preferenceError.value = ''
  meaningsError.value = ''
  const incompleteIndex = meanings.value.findIndex(row => row.ambiguity_key === '' || row.value === '')
  if (incompleteIndex !== -1) {
    meaningsError.value = MEANINGS_INCOMPLETE
    void focusById(meaningValueFieldId(incompleteIndex))
    return
  }
  saving.value = true
  try {
    const view = await assistantSettingsApi.savePreferences({
      role_text: roleText.value.trim(),
      answer_style_text: answerStyleText.value.trim(),
      default_meanings: meanings.value.map(row => ({
        ambiguity_key: row.ambiguity_key,
        value: row.value
      })),
      feedback_sharing: feedbackSharing.value
    })
    applyPreferenceView(view)
    toast.success('偏好已保存')
    emit('changed')
  } catch (error) {
    preferenceError.value = assistantApiErrorDetail(error, PREFERENCE_SAVE_FAILED)
    void focusById(PREFERENCE_ERROR_ID)
  } finally {
    saving.value = false
  }
}

// ===== 团队约定 =====
const tabConventions = computed(() => conventions.value.filter(item => item.kind === activeTab.value))

const hasUnpublishedChanges = (item: ConventionView): boolean => (
  item.draft_body !== null && item.draft_body !== item.body
)

/** 约定状态映射到通用状态域：生效中 = active、已关闭 = inactive、草稿 = pending；文案由这里给出。 */
const conventionStatusKey = (item: ConventionView): ConventionStatusKey => {
  if (item.status === 'draft') return 'pending'
  return item.enabled ? 'active' : 'inactive'
}

const conventionMeta = (item: ConventionView): string => {
  const kind = KIND_LABELS[item.kind]
  if (item.status === 'draft') return `${kind} · 还没发布`
  if (!item.enabled) return `${kind} · 已关闭`
  if (hasUnpublishedChanges(item)) return `${kind} · 有未发布的修改`
  if (item.published_at === null) return `${kind} · 已发布`
  return `${kind} · 管理员 ${formatLocalDate(new Date(item.published_at.replace(' ', 'T'))).slice(5)} 发布`
}

const loadConventions = async (): Promise<void> => {
  const seq = ++conventionRequestSeq
  conventionsState.value = 'loading'
  try {
    const list = await assistantSettingsApi.listConventions()
    if (seq !== conventionRequestSeq) return
    conventions.value = list
    conventionsState.value = 'ready'
  } catch {
    if (seq === conventionRequestSeq) conventionsState.value = 'error'
  }
}

const upsertConvention = (updated: ConventionView): void => {
  const exists = conventions.value.some(item => item.public_id === updated.public_id)
  conventions.value = exists
    ? conventions.value.map(item => (item.public_id === updated.public_id ? updated : item))
    : [updated, ...conventions.value]
}

const reportConventionError = (error: unknown, publicId: string, fallback: string): void => {
  conventionError.value = { publicId, message: assistantApiErrorDetail(error, fallback) }
  // 版本冲突说明别人改过这条约定：刷新列表拿到最新版本，用户可以直接重试。
  if (assistantApiErrorStatus(error) === 409) void loadConventions()
}

const publishConvention = async (item: ConventionView): Promise<void> => {
  if (busyConventionId.value !== null) return
  busyConventionId.value = item.public_id
  conventionError.value = null
  try {
    upsertConvention(await assistantSettingsApi.publishConvention(item.public_id, item.version))
    toast.success('已发布，全团队生效')
    emit('changed')
  } catch (error) {
    reportConventionError(error, item.public_id, PUBLISH_FAILED)
  } finally {
    busyConventionId.value = null
  }
}

const toggleConvention = async (item: ConventionView): Promise<void> => {
  if (busyConventionId.value !== null) return
  busyConventionId.value = item.public_id
  conventionError.value = null
  try {
    upsertConvention(await assistantSettingsApi.setConventionEnabled(item.public_id, {
      enabled: !item.enabled,
      expected_version: item.version
    }))
    emit('changed')
  } catch (error) {
    reportConventionError(error, item.public_id, CONVENTION_UPDATE_FAILED)
  } finally {
    busyConventionId.value = null
  }
}

const deleteConvention = async (item: ConventionView): Promise<void> => {
  if (busyConventionId.value !== null) return
  if (!(await confirmDelete(`约定「${item.title}」`))) return
  busyConventionId.value = item.public_id
  conventionError.value = null
  try {
    await assistantSettingsApi.deleteConvention(item.public_id, item.version)
    conventions.value = conventions.value.filter(convention => convention.public_id !== item.public_id)
    emit('changed')
  } catch (error) {
    reportConventionError(error, item.public_id, CONVENTION_UPDATE_FAILED)
  } finally {
    busyConventionId.value = null
  }
}

// ===== 团队约定：新建 / 编辑 =====
const editorDirty = computed(() => {
  const current = editor.value
  if (current === null) return false
  if (current.mode === 'create') return current.title !== '' || current.body !== ''
  return current.title !== current.baselineTitle || current.body !== current.baselineBody
})

const clearEditorErrors = (): void => {
  editorTitleError.value = ''
  editorBodyError.value = ''
  editorError.value = ''
}

const startCreate = (): void => {
  clearEditorErrors()
  editor.value = { mode: 'create', kind: activeTab.value, title: '', body: '' }
  void focusById(EDITOR_TITLE_FIELD_ID)
}

const startEdit = (item: ConventionView): void => {
  clearEditorErrors()
  const body = item.draft_body ?? item.body
  editor.value = {
    mode: 'edit',
    kind: item.kind,
    publicId: item.public_id,
    version: item.version,
    title: item.title,
    body,
    baselineTitle: item.title,
    baselineBody: body
  }
  void focusById(EDITOR_TITLE_FIELD_ID)
}

const setEditorTitle = (value: unknown): void => {
  if (editor.value !== null) editor.value.title = String(value)
}

const setEditorBody = (value: unknown): void => {
  if (editor.value !== null) editor.value.body = value === undefined ? '' : String(value)
}

const closeEditor = async (): Promise<void> => {
  if (editorBusy.value !== null) return
  if (editorDirty.value && !(await confirmDiscardChanges('close'))) return
  editor.value = null
}

const validateEditor = (): boolean => {
  const current = editor.value
  if (current === null) return false
  editorTitleError.value = current.title.trim() === '' ? '请填写标题' : ''
  editorBodyError.value = current.body.trim() === '' ? '请填写正文' : ''
  if (editorTitleError.value === '' && editorBodyError.value === '') return true
  void focusById(editorTitleError.value !== '' ? EDITOR_TITLE_FIELD_ID : EDITOR_BODY_FIELD_ID)
  return false
}

/** 新建一律存为草稿；编辑只提交改过的字段。 */
const persistEditorDraft = async (current: ConventionEditor): Promise<ConventionView> => {
  if (current.mode === 'create') {
    return assistantSettingsApi.createConvention({
      kind: current.kind,
      title: current.title.trim(),
      body: current.body
    })
  }
  return assistantSettingsApi.updateConvention(current.publicId, {
    ...(current.title !== current.baselineTitle ? { title: current.title.trim() } : {}),
    ...(current.body !== current.baselineBody ? { body: current.body } : {}),
    expected_version: current.version
  })
}

/** 草稿保存后编辑器切到编辑态并带上服务端的版本号：再次发布不会重复新建。 */
const syncEditorToSaved = (saved: ConventionView): void => {
  const body = saved.draft_body ?? saved.body
  editor.value = {
    mode: 'edit',
    kind: saved.kind,
    publicId: saved.public_id,
    version: saved.version,
    title: saved.title,
    body,
    baselineTitle: saved.title,
    baselineBody: body
  }
}

/** 保存草稿后收起编辑器；校验或保存失败时留在原地，已填内容不丢。 */
const saveDraftAndClose = async (): Promise<void> => {
  const current = editor.value
  if (current === null || editorBusy.value !== null || !validateEditor()) return
  editorBusy.value = 'save'
  editorError.value = ''
  try {
    const saved = await persistEditorDraft(current)
    upsertConvention(saved)
    editor.value = null
    toast.success('草稿已保存')
    emit('changed')
  } catch (error) {
    editorError.value = assistantApiErrorDetail(error, DRAFT_SAVE_FAILED)
    void focusById(EDITOR_ERROR_ID)
  } finally {
    editorBusy.value = null
  }
}

/**
 * 先把当前内容存成草稿，再发布这份草稿。发布被拒时草稿仍然保留，编辑器留在原地可修改后重试；
 * 重试时草稿没有改动就直接发布，不再重复提交。
 */
const publishEditor = async (): Promise<void> => {
  const current = editor.value
  if (current === null || editorBusy.value !== null || !validateEditor()) return
  editorBusy.value = 'save'
  editorError.value = ''
  try {
    if (current.mode === 'create' || editorDirty.value) {
      const saved = await persistEditorDraft(current)
      upsertConvention(saved)
      syncEditorToSaved(saved)
      emit('changed')
    }
    const pending = editor.value
    if (pending === null || pending.mode !== 'edit') return
    editorBusy.value = 'publish'
    upsertConvention(await assistantSettingsApi.publishConvention(pending.publicId, pending.version))
    editor.value = null
    toast.success('已发布，全团队生效')
    emit('changed')
  } catch (error) {
    editorError.value = assistantApiErrorDetail(error, editorBusy.value === 'publish' ? PUBLISH_FAILED : DRAFT_SAVE_FAILED)
    void focusById(EDITOR_ERROR_ID)
  } finally {
    editorBusy.value = null
  }
}

const setTab = async (value: unknown): Promise<void> => {
  if (value !== 'guidance' && value !== 'knowledge') return
  if (value === activeTab.value) return
  if (editor.value !== null) {
    if (editorBusy.value !== null) return
    if (editorDirty.value && !(await confirmDiscardChanges('close'))) return
    editor.value = null
  }
  activeTab.value = value
}

// ===== 我的口径申请：读取 =====
const loadMetricRequests = async (): Promise<void> => {
  const seq = ++metricRequestSeq
  metricRequestsState.value = 'loading'
  try {
    const list = await listMyMetricRequests()
    if (seq !== metricRequestSeq) return
    metricRequests.value = list
    metricRequestsState.value = 'ready'
  } catch {
    if (seq !== metricRequestSeq) return
    metricRequestsState.value = 'error'
  }
}

/** 管理员写的那句话按处理结果称呼：未通过、停用，或通过时的备注。 */
const noteLabel = (item: MetricRequestView): string => {
  if (item.status === 'REJECTED') return '未通过原因'
  return item.status === 'RETIRED' ? '停用原因' : '处理备注'
}

// ===== 打开与关闭 =====
const reset = (): void => {
  preferencesState.value = 'idle'
  termsState.value = 'idle'
  terms.value = []
  conventionsState.value = 'idle'
  conventions.value = []
  activeTab.value = 'guidance'
  editor.value = null
  editorBusy.value = null
  busyConventionId.value = null
  meanings.value = []
  meaningsError.value = ''
  preferenceError.value = ''
  conventionError.value = null
  metricRequestsState.value = 'idle'
  metricRequests.value = []
  savedSnapshot.value = snapshot()
}

const handleDialogOpenChange = async (open: boolean): Promise<void> => {
  if (open) return
  if (saving.value || editorBusy.value !== null || closeGuardPending.value) return
  if (preferenceDirty.value || editorDirty.value) {
    closeGuardPending.value = true
    try {
      if (!(await confirmDiscardChanges('close'))) return
    } finally {
      closeGuardPending.value = false
    }
  }
  emit('update:open', false)
}

watch(() => props.open, (open) => {
  if (!open) return
  reset()
  void loadPreferences()
  void loadConventions()
  void loadMetricRequests()
}, { immediate: true })
</script>

<template>
  <Dialog :open="open" @update:open="handleDialogOpenChange">
    <DialogContent size="lg" class="assistant-preferences-dialog">
      <DialogHeader>
        <DialogTitle>我的偏好与团队约定</DialogTitle>
        <DialogDescription class="sr-only">
          偏好只对你自己生效；团队约定由管理员维护，发布后对全团队生效；口径申请是你提交给管理员的登记请求，通过后对全团队生效。
        </DialogDescription>
      </DialogHeader>

      <div class="assistant-preferences-dialog__body grid gap-space-4 sm:grid-cols-2">
        <!-- 我的偏好 -->
        <section
          class="grid min-w-0 content-start gap-space-4 rounded-lg border border-hairline p-space-4"
          :aria-labelledby="`${labelIdPrefix}-preferences-title`"
        >
          <div class="grid gap-space-1">
            <h3 :id="`${labelIdPrefix}-preferences-title`" class="m-0 text-body-strong text-foreground">我的偏好</h3>
            <p class="m-0 text-caption text-muted-foreground">只对你自己生效。助手用它调整说法和默认值，不会因此多做任何事。</p>
          </div>

          <div v-if="preferencesLoading" class="grid gap-space-3" aria-busy="true" aria-label="正在加载我的偏好">
            <Skeleton class="h-control" />
            <Skeleton class="h-control" />
            <Skeleton class="h-space-8" />
          </div>

          <div v-else-if="preferencesFailed" class="grid justify-items-start gap-space-2" role="alert">
            <p class="m-0 text-caption text-tone-danger">{{ PREFERENCE_LOAD_FAILED }}</p>
            <Button type="button" variant="outline" size="sm" class="max-[767px]:min-h-touch-target" @click="loadPreferences">重试</Button>
          </div>

          <form v-else class="grid gap-space-4" novalidate @submit.prevent="savePreferences">
            <TextareaField
              :id="ROLE_FIELD_ID"
              :model-value="roleText"
              label="我的角色和负责范围"
              placeholder="例如：华东区销售，负责 12 家客户"
              :maxlength="ROLE_MAX_LENGTH"
              @update:model-value="roleText = $event === undefined ? '' : String($event)"
            />
            <TextareaField
              :id="STYLE_FIELD_ID"
              :model-value="answerStyleText"
              label="希望回答怎么写"
              placeholder="例如：先给结论，尽量短"
              :maxlength="STYLE_MAX_LENGTH"
              @update:model-value="answerStyleText = $event === undefined ? '' : String($event)"
            />

            <div role="group" class="grid gap-space-2" :aria-labelledby="MEANINGS_LABEL_ID">
              <div class="flex min-h-control-xs items-center justify-between gap-space-2">
                <span :id="MEANINGS_LABEL_ID" class="text-caption font-medium text-foreground">常用说法的默认含义</span>
                <Button
                  v-if="canAddMeaning"
                  type="button"
                  variant="ghost"
                  class="h-space-6 w-space-6 shrink-0 px-space-1 max-[767px]:h-touch-target max-[767px]:min-w-touch-target"
                  aria-label="添加一条默认含义"
                  @click="addMeaning"
                >
                  <Plus aria-hidden="true" />
                </Button>
              </div>
              <p v-if="terms.length === 0" class="m-0 text-caption text-muted-foreground">暂时没有可设置的说法</p>
              <div
                v-for="(row, index) in meaningRows"
                :key="row.id"
                class="flex flex-wrap items-center gap-space-2"
              >
                <span class="text-caption text-foreground">我说</span>
                <Select :model-value="row.ambiguity_key" @update:model-value="setMeaningTerm(index, $event)">
                  <SelectTrigger
                    class="w-auto min-w-[var(--menu-min-width)] max-w-full"
                    :aria-label="`第 ${index + 1} 条的说法`"
                  >
                    <SelectValue placeholder="选择说法" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem v-for="term in row.availableTerms" :key="term.key" :value="term.key">{{ term.term }}</SelectItem>
                  </SelectContent>
                </Select>
                <span class="text-caption text-foreground">时，默认指</span>
                <Select
                  :model-value="row.value"
                  :disabled="row.ambiguity_key === ''"
                  @update:model-value="setMeaningValue(index, $event)"
                >
                  <SelectTrigger
                    :id="meaningValueFieldId(index)"
                    class="w-auto min-w-[var(--menu-min-width)] max-w-full"
                    :aria-label="`第 ${index + 1} 条的默认含义`"
                  >
                    <SelectValue placeholder="选择含义" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem v-for="candidate in row.candidates" :key="candidate.value" :value="candidate.value">
                      {{ candidate.label }}
                    </SelectItem>
                  </SelectContent>
                </Select>
                <Button
                  type="button"
                  variant="ghost"
                  class="h-space-6 w-space-6 shrink-0 px-space-1 max-[767px]:h-touch-target max-[767px]:min-w-touch-target"
                  :aria-label="`删除第 ${index + 1} 条默认含义`"
                  @click="removeMeaning(index)"
                >
                  <X aria-hidden="true" />
                </Button>
              </div>
              <p v-if="meaningsError" class="m-0 text-caption font-medium text-tone-danger" role="alert">{{ meaningsError }}</p>
            </div>

            <SelectField
              :model-value="feedbackSharing"
              label="点「没用」时是否把这段对话用于改进"
              :options="FEEDBACK_SHARING_OPTIONS"
              @update:model-value="setFeedbackSharing"
            />

            <p
              v-if="preferenceError"
              :id="PREFERENCE_ERROR_ID"
              class="m-0 text-caption font-medium text-tone-danger"
              role="alert"
              tabindex="-1"
            >{{ preferenceError }}</p>

            <div>
              <Button type="submit" class="max-[767px]:min-h-touch-target" :loading="saving">保存</Button>
            </div>
          </form>
        </section>

        <!-- 团队约定 -->
        <section
          class="grid min-w-0 content-start gap-space-4 rounded-lg border border-hairline p-space-4"
          :aria-labelledby="`${labelIdPrefix}-conventions-title`"
        >
          <div class="grid gap-space-1">
            <h3 :id="`${labelIdPrefix}-conventions-title`" class="m-0 text-body-strong text-foreground">团队约定</h3>
            <p class="m-0 text-caption text-muted-foreground">管理员维护，全团队生效。指导是每次都遵守的规则，知识是问到时才查的资料。发布后才生效。</p>
          </div>

          <div v-if="conventionsState === 'loading'" class="grid gap-space-3" aria-busy="true" aria-label="正在加载团队约定">
            <Skeleton class="h-space-8" />
            <Skeleton class="h-space-8" />
            <Skeleton class="h-space-8" />
          </div>

          <div v-else-if="conventionsState === 'error'" class="grid justify-items-start gap-space-2" role="alert">
            <p class="m-0 text-caption text-tone-danger">{{ CONVENTION_LOAD_FAILED }}</p>
            <Button type="button" variant="outline" size="sm" class="max-[767px]:min-h-touch-target" @click="loadConventions">重试</Button>
          </div>

          <template v-else>
            <div class="flex items-center justify-between gap-space-2">
              <Tabs :model-value="activeTab" @update:model-value="setTab">
                <TabsList>
                  <TabsTrigger value="guidance">指导</TabsTrigger>
                  <TabsTrigger value="knowledge">知识</TabsTrigger>
                </TabsList>
              </Tabs>
              <Button
                v-if="canManageConventions && editor === null"
                type="button"
                variant="outline"
                size="sm"
                class="max-[767px]:min-h-touch-target"
                @click="startCreate"
              >
                <Plus aria-hidden="true" />
                新建
              </Button>
            </div>

            <form
              v-if="editor !== null"
              class="grid gap-space-3 rounded-lg bg-muted p-space-3"
              novalidate
              :aria-label="`${editor.mode === 'create' ? '新建' : '编辑'}${KIND_LABELS[editor.kind]}`"
              @submit.prevent="saveDraftAndClose"
            >
              <InputField
                :id="EDITOR_TITLE_FIELD_ID"
                :model-value="editor.title"
                label="标题"
                :maxlength="CONVENTION_TITLE_MAX_LENGTH"
                :error="editorTitleError"
                required
                @update:model-value="setEditorTitle"
              />
              <TextareaField
                :id="EDITOR_BODY_FIELD_ID"
                :model-value="editor.body"
                label="正文"
                :rows="10"
                :maxlength="CONVENTION_BODY_MAX_LENGTH"
                :error="editorBodyError"
                required
                @update:model-value="setEditorBody"
              />
              <p
                v-if="editorError"
                :id="EDITOR_ERROR_ID"
                class="m-0 text-caption font-medium text-tone-danger"
                role="alert"
                tabindex="-1"
              >{{ editorError }}</p>
              <div class="flex flex-wrap items-center justify-end gap-space-2">
                <Button type="button" variant="ghost" size="sm" class="max-[767px]:min-h-touch-target" :disabled="editorBusy !== null" @click="closeEditor">取消</Button>
                <Button
                  type="submit"
                  variant="outline"
                  size="sm"
                  class="max-[767px]:min-h-touch-target"
                  :loading="editorBusy === 'save'"
                  :disabled="editorBusy !== null"
                >保存草稿</Button>
                <Button
                  type="button"
                  size="sm"
                  class="max-[767px]:min-h-touch-target"
                  :loading="editorBusy === 'publish'"
                  :disabled="editorBusy !== null"
                  @click="publishEditor"
                >发布</Button>
              </div>
            </form>

            <p v-if="tabConventions.length === 0" class="m-0 text-caption text-muted-foreground" role="status">还没有团队约定</p>
            <ul v-else class="m-0 grid list-none gap-space-2 p-0">
              <li
                v-for="item in tabConventions"
                :key="item.public_id"
                class="grid gap-space-2 rounded-lg border border-hairline p-space-3"
              >
                <div class="flex items-start justify-between gap-space-2">
                  <Collapsible v-slot="{ open }" class="min-w-0 flex-1">
                    <CollapsibleTrigger as-child>
                      <button
                        type="button"
                        class="flex min-h-[var(--control-h-md)] w-full min-w-0 items-center gap-space-2 rounded-sm text-left text-body font-medium text-foreground max-[767px]:min-h-touch-target"
                      >
                        <span class="min-w-0 break-words">{{ item.title }}</span>
                        <ChevronDown
                          class="size-icon-sm shrink-0 text-muted-foreground transition-transform"
                          :class="open ? 'rotate-180' : ''"
                          aria-hidden="true"
                        />
                      </button>
                    </CollapsibleTrigger>
                    <CollapsibleContent :inert="!open">
                      <p class="m-0 pt-space-2 text-body whitespace-pre-wrap text-foreground [overflow-wrap:anywhere]">{{ item.body }}</p>
                    </CollapsibleContent>
                  </Collapsible>
                  <StatusBadge
                    type="generic"
                    :status="conventionStatusKey(item)"
                    :label="CONVENTION_STATUS_LABELS[conventionStatusKey(item)]"
                    size="small"
                  />
                </div>
                <p class="m-0 text-caption text-muted-foreground" data-convention-meta>{{ conventionMeta(item) }}</p>

                <p
                  v-if="conventionError?.publicId === item.public_id"
                  class="m-0 text-caption font-medium text-tone-danger"
                  role="alert"
                >{{ conventionError.message }}</p>

                <div v-if="canManageConventions" class="flex flex-wrap items-center gap-space-1">
                  <Button type="button" variant="ghost" size="sm" class="max-[767px]:min-h-touch-target" :disabled="busyConventionId !== null" @click="startEdit(item)">编辑</Button>
                  <Button
                    v-if="item.status === 'draft' || hasUnpublishedChanges(item)"
                    type="button"
                    variant="ghost"
                    size="sm"
                    class="max-[767px]:min-h-touch-target"
                    :loading="busyConventionId === item.public_id"
                    :disabled="busyConventionId !== null"
                    @click="publishConvention(item)"
                  >发布</Button>
                  <Button
                    v-if="item.status !== 'draft'"
                    type="button"
                    variant="ghost"
                    size="sm"
                    class="max-[767px]:min-h-touch-target"
                    :loading="busyConventionId === item.public_id"
                    :disabled="busyConventionId !== null"
                    @click="toggleConvention(item)"
                  >{{ item.enabled ? '关闭' : '启用' }}</Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    class="text-tone-danger max-[767px]:min-h-touch-target"
                    :loading="busyConventionId === item.public_id"
                    :disabled="busyConventionId !== null"
                    @click="deleteConvention(item)"
                  >删除</Button>
                </div>
              </li>
            </ul>
          </template>
        </section>

        <!-- 我的口径申请 -->
        <section
          class="grid min-w-0 content-start gap-space-4 rounded-lg border border-hairline p-space-4 sm:col-span-2"
          :aria-labelledby="`${labelIdPrefix}-metric-requests-title`"
        >
          <div class="grid gap-space-1">
            <h3 :id="`${labelIdPrefix}-metric-requests-title`" class="m-0 text-body-strong text-foreground">我的口径申请</h3>
            <p class="m-0 text-caption text-muted-foreground">在助手里点「把这个口径登记成常用指标」提交的申请。管理员通过后全团队按它计算；这里只有你自己的。</p>
          </div>

          <div v-if="metricRequestsState === 'loading'" class="grid gap-space-3" aria-busy="true" aria-label="正在加载我的口径申请">
            <Skeleton class="h-space-8" />
            <Skeleton class="h-space-8" />
          </div>

          <div v-else-if="metricRequestsState === 'error'" class="grid justify-items-start gap-space-2" role="alert">
            <p class="m-0 text-caption text-tone-danger">{{ METRIC_REQUEST_LOAD_FAILED }}</p>
            <Button type="button" variant="outline" size="sm" class="max-[767px]:min-h-touch-target" @click="loadMetricRequests">重试</Button>
          </div>

          <p
            v-else-if="metricRequests.length === 0"
            class="m-0 text-caption text-muted-foreground"
            data-testid="metric-requests-empty"
          >还没有提交过口径申请</p>

          <ul v-else class="m-0 grid list-none gap-space-2 p-0" data-testid="metric-request-list">
            <li
              v-for="item in metricRequests"
              :key="item.public_id"
              class="grid gap-space-2 rounded-lg border border-hairline p-space-3 sm:flex sm:items-start sm:justify-between sm:gap-space-3"
              :data-request-status="item.status"
            >
              <div class="grid min-w-0 gap-space-1">
                <span class="min-w-0 break-words text-body font-medium text-foreground">{{ item.title }}</span>
                <span class="min-w-0 text-caption text-muted-foreground [overflow-wrap:anywhere]">{{ item.definition_text }}</span>
                <span
                  v-if="item.admin_note"
                  class="min-w-0 text-caption text-muted-foreground [overflow-wrap:anywhere]"
                  data-testid="metric-request-note"
                >{{ noteLabel(item) }}：{{ item.admin_note }}</span>
              </div>
              <StatusBadge
                type="generic"
                :status="METRIC_REQUEST_STATUS[item.status].tone"
                :label="METRIC_REQUEST_STATUS[item.status].label"
                size="small"
              />
            </li>
          </ul>
        </section>
      </div>
    </DialogContent>
  </Dialog>
</template>

<style lang="scss">
/* DialogContent 经 Portal 渲染，scoped 样式无法命中；标题固定、正文区滚动。 */
.assistant-preferences-dialog {
  display: flex;
  flex-direction: column;
  max-height: min(90vh, 90dvh);
  overflow: hidden;
}

.assistant-preferences-dialog__body {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
}
</style>
