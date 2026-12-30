<script setup lang="ts">
import { computed, nextTick, onActivated, onDeactivated, onMounted, onUnmounted, provide, ref, shallowReactive, shallowRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import { toast } from 'vue-sonner'
import { isAxiosError } from 'axios'
import { assistantApi, parseStageEvent, StageNameSchema, submitInputStream } from '@/api/assistant'
import { ArrowDown, ArrowUp, AtSign, ChevronDown, ImagePlus, Info, LoaderCircle, Lock, MessageSquare, Plus, RotateCcw, Slash, Square, X } from 'lucide-vue-next'
import type { AssistantTurn, ConversationAttachmentRef, ConversationMessageAttachment, ConversationRecordRef, StageEvent, StageName, StageSegment, SubmitAssistantInput } from '@/api/assistant'
import customerApi, { type CustomerResponse } from '@/api/customer'
import { opportunityApi, type OpportunityListResponse } from '@/api/opportunity'
import { contractApi, type ContractListResponse } from '@/api/contract'
import { usePermissionStore } from '@/stores/permissions'
import { getActivePinia } from 'pinia'
import { useUserStore } from '@/stores/user'
import { useTeamStore } from '@/stores/team'
import { useHeaderStore } from '@/stores/header'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Popover, PopoverAnchor, PopoverContent } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import { Textarea } from '@/components/ui/textarea'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { ZodError } from 'zod'
import AgentUIMessage from '@/components/agent-ui/AgentUIMessage.vue'
import { FORM_CARRY_KEY, type FormCarry } from '@/components/agent-ui/useAgentInteractionState'
import AgentUIBanner from '@/components/agent-ui/AgentUIBanner.vue'
import AgentUIProcessBlock from '@/components/agent-ui/AgentUIProcessBlock.vue'
import DataViewStatePanel from '@/components/crmwolf/DataViewStatePanel.vue'
import FeedbackAlert from '@/components/crmwolf/FeedbackAlert.vue'
import type { AgentUIAction } from '@/schemas/agent-contracts/ui-actions'
import { CONVERSATION_LOAD_POLICIES, LOGIN_EXPIRED_MESSAGE, classifyConversationLoadError, responseDetail, type ConversationLoadError } from '@/components/sales-assistant/conversationLoadError'
import type { ProcessBlock, ProcessItemMeta, ProcessItemStatus } from '@/components/agent-ui/agentUIProcess'
import type { FeedbackError } from '@/types/feedback'
import type { VerifyRoute } from '@/types/agentUi'
import type { EntityRef, JsonObject } from '@/schemas/agent-contracts/common'
import type { AgentUIEnvelope } from '@/schemas/agent-contracts/ui-envelope'
import { flattenAgentUIBlocks, type AgentUIRenderableBlock } from '@/schemas/agent-contracts/ui-blocks'
import type {
  AssistantCapabilities, AssistantTaskView, TaskWaiting, ConversationView, ConversationReply, ConversationRequestStatus, ConversationBoundary, ConversationProjection,
  ConversationLink, ConversationMessageRecord, ConversationRecordKind, PendingEntityDraft, TaskKind
} from '@/schemas/assistant-contracts'
import type { MetricRequestView } from '@/schemas/assistantMetricRequest'
import { assistantEntityDetailRoute, assistantPageRoute } from '@/components/agent/agentEntityNavigation'
import { customerDetailRoute, isCustomerPublicId } from '@/utils/customerRoutes'
import { handOffAssistantTurn, reclaimAssistantTurn, type BackgroundTurn } from '@/components/sales-assistant/assistantBackgroundTurn'
import { assistantApiErrorDetail } from '@/components/sales-assistant/assistantApiError'
import { assistantCommandReplyLabel } from '@/components/sales-assistant/replyLabel'
import type { InteractionBlock } from '@/components/sales-assistant/replyLabel'
import { resolveInteractionCommand } from '@/components/sales-assistant/interactionCommand'
import { useAssistantPendingStore } from '@/stores/assistantPending'
import { assistantSettingsApi } from '@/api/assistantSettings'
import { assistantConversationsApi } from '@/api/assistantConversations'
import type { SavedQuestionView } from '@/schemas/assistantSettings'
import { confirmDialog } from '@/utils/confirmDialog'
import AssistantMessageActions from '@/components/sales-assistant/AssistantMessageActions.vue'
import AssistantTurnTraceSheet from '@/components/sales-assistant/AssistantTurnTraceSheet.vue'
import AssistantTopBar from '@/components/sales-assistant/AssistantTopBar.vue'
import AssistantQuickQuestions from '@/components/sales-assistant/AssistantQuickQuestions.vue'
import AssistantContextIndicator from '@/components/sales-assistant/AssistantContextIndicator.vue'
import AssistantWaitingHint from '@/components/sales-assistant/AssistantWaitingHint.vue'
import AssistantPendingSummary, { type AssistantPendingScope } from '@/components/sales-assistant/AssistantPendingSummary.vue'
import SavedQuestionsDialog from '@/components/sales-assistant/SavedQuestionsDialog.vue'
import { ASSISTANT_CONTEXT_RECORD_KEY, parseContextRecord, type AssistantContextRecord } from '@/components/sales-assistant/assistantContextRecord'
import { takeAssistantSearchPrompt } from '@/components/sales-assistant/assistantSearchPrompt'
import { useGlobalSearchStore } from '@/stores/globalSearch'
import { cardNoticeKey, isSameWait, useInteractionCardState } from '@/components/sales-assistant/useInteractionCardState'
import { useAssistantAutoScroll } from '@/components/sales-assistant/useAssistantAutoScroll'
import { useMobileViewport } from '@/composables/useMobileViewport'

interface ChatEntry {
  id: number
  serverId?: string | undefined
  ownTask?: AssistantTaskView | null | undefined
  boundary?: ConversationBoundary | null | undefined
  role: 'user' | 'assistant'
  text: string
  waiting: TaskWaiting | null
  at?: Date | undefined
  /** Historical messages never hold authoritative task state or interactive cards. */
  replayed: boolean
  animateEnter?: boolean | undefined
  outcome?: NonNullable<ConversationView['messages'][number]['outcome']> | undefined
  ui?: AgentUIEnvelope | null | undefined
  links?: ConversationLink[] | undefined
  attachments?: ConversationMessageAttachment[] | undefined
  projection?: ConversationProjection | null | undefined
  explicitAction?: string | null | undefined
  /** Record chips a sent message pointed at (`@` picks and the record carried in from the page). */
  records?: ConversationMessageRecord[] | undefined
  /** A card choice's message: the question behind the card, which「编辑重问」puts back instead of the option. */
  reaskText?: string | undefined
  /** This answer nominated `ownTask`; that task's first card closes this same message (先查再写). */
  mergedWriteCard?: boolean | undefined
}

const router = useRouter()

const activePinia = getActivePinia()
const userStore = activePinia !== undefined ? useUserStore(activePinia) : null
const teamStore = activePinia !== undefined ? useTeamStore(activePinia) : null
const task = shallowRef<AssistantTaskView | null>(null)
// 聊天改写重签的表单沿用用户手填的值；换任务即作废。
const formCarry: { current: FormCarry | null } = { current: null }
provide(FORM_CARRY_KEY, formCarry)
watch(() => task.value?.public_id, () => { formCarry.current = null })
let disposed = false
let navigationVersion = 0
let viewRequestSequence = 0
let appliedViewRequest = 0
let historyExtended = false
onUnmounted(() => { disposed = true })

const props = defineProps<{
  optionalMarker?: boolean
  /** The conversation to open; null opens the owner's latest one. */
  conversationId?: string | null
  contextRecord?: AssistantContextRecord | null
  /** A waiting task to bring into view once the conversation has loaded. */
  focusTaskId?: string | null
}>()
const emit = defineEmits<{
  (e: 'task-updated', task: AssistantTaskView, replyMessage: string): void
  (e: 'task-created', task: AssistantTaskView): void
  (e: 'opened', conversationId: string): void
  /** The rep asked for another conversation: the latest one, a named one, or a brand-new one. */
  (e: 'switch-conversation', target: { kind: 'latest' } | { kind: 'id'; conversationId: string; taskPublicId?: string } | { kind: 'new' }): void
  /** The rep removed the record carried in from the page. */
  (e: 'context-dropped'): void
}>()
const permissionStore = getActivePinia() !== undefined ? usePermissionStore() : null
const activeConversationId = (): string => conversation.value?.public_id ?? props.conversationId ?? ''
/** The record stashed by the detail page the rep came from; read once, then it is this page's to drop. */
const pageContextRecord = shallowRef<AssistantContextRecord | null>(null)
const contextRecordLabel = computed(() => {
  const record = pageContextRecord.value
  return record === null ? '' : `当前：${record.name || RECORD_KIND_LABELS[record.kind]}`
})
const takeContextRecord = (): AssistantContextRecord | null => {
  try {
    const raw = window.sessionStorage.getItem(ASSISTANT_CONTEXT_RECORD_KEY)
    if (raw === null) return props.contextRecord ?? null
    window.sessionStorage.removeItem(ASSISTANT_CONTEXT_RECORD_KEY)
    return parseContextRecord(JSON.parse(raw)) ?? props.contextRecord ?? null
  } catch {
    // Storage unavailable or malformed: the prop (from the URL) is the fallback.
    return props.contextRecord ?? null
  }
}
const dropContextRecord = (): void => {
  pageContextRecord.value = null
  emit('context-dropped')
}

// Wire snapshots are replaced, not deeply mutated. React only to list and entry changes.
const entries = shallowRef<ChatEntry[]>(shallowReactive([]))
const inputText = ref('')
const composerRef = ref<{ el: HTMLTextAreaElement | null } | null>(null)
const getComposerEl = (): HTMLTextAreaElement | null => composerRef.value?.el ?? null
const syncComposerHeight = (): void => {
  const textarea = getComposerEl()
  if (textarea === null) return
  textarea.style.height = 'auto'
  const computedStyle = typeof window !== 'undefined' ? window.getComputedStyle(textarea) : null
  const parsedLineHeight = computedStyle ? Number.parseFloat(computedStyle.lineHeight) : Number.NaN
  const lineHeight = Number.isFinite(parsedLineHeight) && parsedLineHeight > 0 ? parsedLineHeight : 22
  const parsedMinHeight = computedStyle ? Number.parseFloat(computedStyle.minHeight) : Number.NaN
  const minHeight = Number.isFinite(parsedMinHeight) && parsedMinHeight > 0 ? parsedMinHeight : 60
  const viewportCap = typeof window !== 'undefined' && window.innerHeight > 0 ? window.innerHeight * 0.3 : lineHeight * 8
  const maxHeight = Math.max(minHeight, Math.min(lineHeight * 8, viewportCap))
  if (inputText.value === '') {
    textarea.style.height = ''
    textarea.style.overflowY = 'hidden'
    return
  }
  const contentHeight = textarea.scrollHeight
  if (contentHeight <= minHeight) {
    textarea.style.height = ''
    textarea.style.overflowY = 'hidden'
    return
  }
  const nextHeight = Math.min(contentHeight, maxHeight)
  textarea.style.height = `${nextHeight}px`
  textarea.style.overflowY = contentHeight > maxHeight ? 'auto' : 'hidden'
}
watch(inputText, () => {
  void nextTick(syncComposerHeight)
})
const isMobileViewport = useMobileViewport()
const mobileComposerExpanded = ref(false)
const mobileKeyboardOpen = ref(false)
const mobileKeyboardInset = ref(0)
const setMobileNavHidden = (hidden: boolean): void => {
  if (getActivePinia() === undefined) return
  useHeaderStore().setMobileBottomNavHidden(hidden)
}
const updateMobileKeyboardState = (): void => {
  if (!isMobileViewport.value || typeof window === 'undefined' || window.visualViewport == null) {
    mobileKeyboardOpen.value = false
    mobileKeyboardInset.value = 0
    return
  }
  const vv = window.visualViewport
  const inset = Math.max(0, Math.round(window.innerHeight - vv.height - vv.offsetTop))
  mobileKeyboardInset.value = inset
  mobileKeyboardOpen.value = inset > 120
}
const onVisualViewportResize = (): void => {
  updateMobileKeyboardState()
  syncComposerHeight()
  scrollIfPinned(false)
}
onMounted(() => {
  updateMobileKeyboardState()
  syncComposerHeight()
  window.addEventListener('resize', syncComposerHeight)
  window.visualViewport?.addEventListener('resize', onVisualViewportResize)
  window.visualViewport?.addEventListener('scroll', onVisualViewportResize)
})
onUnmounted(() => {
  window.removeEventListener('resize', syncComposerHeight)
  window.visualViewport?.removeEventListener('resize', onVisualViewportResize)
  window.visualViewport?.removeEventListener('scroll', onVisualViewportResize)
  mobileKeyboardInset.value = 0
  setMobileNavHidden(false)
})
const submitting = ref(false)
const sendingText = ref(false)
const { heldActionIds, holdAction, releaseAction, interactionNotices, clearCardNotice, reusableRequestId } = useInteractionCardState()
const seq = ref(0)
const conversation = shallowRef<ConversationView | null>(null)
const loadingConversation = ref(true)
const historyError = ref('')
/** Why the last conversation load failed; describes the error only while historyError still shows its title. */
const loadFailure = shallowRef<ConversationLoadError | null>(null)
const globalSearchStore = getActivePinia() !== undefined ? useGlobalSearchStore() : null
const applyPendingSearchPrompt = (): void => {
  const prompt = takeAssistantSearchPrompt()
  if (prompt === null) return
  if (inputText.value.trim() === '') {
    inputText.value = prompt
  }
  if (isMobileViewport.value) {
    mobileComposerExpanded.value = true
  }
  void nextTick(() => {
    syncComposerHeight()
    const textarea = getComposerEl()
    if (textarea === null) return
    textarea.focus({ preventScroll: true })
    const end = textarea.value.length
    textarea.setSelectionRange(end, end)
  })
}
if (globalSearchStore !== null) {
  watch(
    () => globalSearchStore.assistantPromptRevision,
    () => {
      // Only consume immediately when this conversation is already loaded; otherwise loadConversation consumes it.
      if (conversation.value !== null && !loadingConversation.value) {
        applyPendingSearchPrompt()
      }
    },
  )
}
const retryingLoad = ref(false)
const routing = ref(false)
const activeLoopEntryId = ref<string | null>(null)
const liveLoopProcess = ref<ProcessBlock | null>(null)
let loopAbortController: AbortController | null = null
const olderCursor = ref<number | null>(null)
const unacceptedText = ref('')
const lostSend = shallowRef<LostSend | null>(null)
const lostSendBlocking = computed(() => lostSend.value !== null && lostSend.value.phase !== 'not_saved')
/** Same content after a confirmed not-saved send keeps its key, so the server can never save it twice. */
const requestKey = (fingerprint: string): string => {
  const lost = lostSend.value
  return lost?.phase === 'not_saved' && lost.fingerprint === fingerprint ? lost.key : crypto.randomUUID()
}

const SESSION_UPDATED_MESSAGE = '会话已更新，请查看最新提示；未发送的内容可重新提交。'
const REJECTED_SUBMIT_MESSAGE = '提交未成功，请按提示修改后再试。'
const NOT_SAVED_MESSAGE = '网络不稳定，尚未保存。内容都在，可直接重试。'
const UNCONFIRMED_MESSAGE = '暂未确认是否写入，为避免重复，请先核对结果。'
const WEAK_NETWORK_NOTICE = '网络波动，正在恢复进度…'
const RECONCILE_LOCKED_HINT = '正在核对保存结果，暂不可输入'
const RECONCILE_CHECKING_STATUS = '正在核对是否已保存到 CRM…'
const RECONCILE_BANNER_TITLE = '正在核对保存结果'
const RECONCILE_BANNER_BODY = '暂未收到确认，正在核对是否已写入 CRM，期间不会重复提交。'
const RECONCILE_NOT_WRITTEN_NOTICE = '上次未写入，内容都在，可重新确认。'
const PENDING_RESUME_FALLBACK_NOTICE = '上一条发送尚未完成'
// Lost-response checks back off 2/4/8/16/30 s (about one minute) before handing over to 「查看结果」.
const LOST_SEND_DELAYS_MS = [2_000, 4_000, 8_000, 16_000, 30_000]
const RECONCILE_DELAYS_MS = [2_000, 4_000, 8_000, 16_000]
const RECOVERY_POLL_DELAYS_MS = [1_000, 2_000, 4_000, 8_000, 15_000]
const WEAK_NETWORK_DELAYS_MS = [2_000, 4_000, 8_000, 15_000, 30_000]
type CommandFailure = 'conflict' | 'auth' | 'rejected'
type CommandOutcome = 'accepted' | 'explicit' | 'not_saved' | 'unconfirmed' | 'conflict'
/**
 * A keyed send whose response never arrived. The client only asks the server what
 * became of `key`; it never resends on its own. A resend after `not_saved` reuses `key`.
 */
interface LostSend {
  key: string
  fingerprint: string
  phase: 'checking' | 'not_saved' | 'unconfirmed'
  /** The card shows its own not-saved banner, so the composer stays quiet. */
  cardNotice: boolean
  onNotSaved: () => void
  /** The server confirmed it landed after the response was lost. */
  onAccepted?: (() => void) | undefined
  /** A classified 409 (e.g. ACTION_EXPIRED) the caller explains on its own card; true suppresses the generic banner. */
  onRejected?: ((error: unknown) => boolean) | undefined
}
type KeyedSend = Omit<LostSend, 'phase'>
interface CommandDispatch {
  outcome: CommandOutcome
  detail: string
}

const OUT_OF_RANGE_KIND = '请从卡片给出的活动类型中选择'
const EMPTY_CONVERSATION_TITLE = '问我客户、商机、合同、回款的任何事'
const EMPTY_CONVERSATION_HINT = '也可以直接说一次刚发生的沟通，我会先整理草稿，确认后再写入 CRM。'
const SAMPLE_CUSTOMER = '云杉科技'
interface EmptySuggestion {
  label: string
  text: string
  /** The card starts a recording, so it is marked like the write-type quick questions. */
  write: boolean
}
const EMPTY_SUGGESTIONS: readonly EmptySuggestion[] = [
  { label: '问问进展', text: `${SAMPLE_CUSTOMER}最近三次跟进都聊了什么？`, write: false },
  { label: '看看数字', text: '本月回款率比上月降了多少？哪些客户逾期了？', write: false },
  { label: '记一次沟通', text: `今天下午和${SAMPLE_CUSTOMER}开了线上会，聊了 POC 部署，下周二上线`, write: true },
]
/** Started from a record's detail page, the cards talk about that record instead of the sample customer. */
const emptySuggestions = computed<readonly EmptySuggestion[]>(() => {
  const customer = pageContextRecord.value?.kind === 'customer' ? pageContextRecord.value.name : ''
  if (customer === '' || customer === SAMPLE_CUSTOMER) return EMPTY_SUGGESTIONS
  return EMPTY_SUGGESTIONS.map((suggestion) => ({ ...suggestion, text: suggestion.text.split(SAMPLE_CUSTOMER).join(customer) }))
})
const LIVE_STAGE_STATUS: Record<LiveStage['status'], ProcessItemStatus> = {
  pending: 'PENDING',
  running: 'RUNNING',
  done: 'COMPLETED',
  failed: 'FAILED',
  awaiting: 'WAITING',
}

const conflictDetail = (error: unknown): string => (isAxiosError(error) ? responseDetail(error.response?.data) : '')

const explicitCommandFailure = (error: unknown): CommandFailure | null => {
  if (!isAxiosError(error)) return null
  const status = error.response?.status
  if (status === 401) return 'auth'
  if (status === 409) return 'conflict'
  if (status === 400 || status === 403 || status === 404 || status === 422) return 'rejected'
  return null
}

const waiting = computed<TaskWaiting | null>(() => task.value?.waiting ?? null)
const isTerminal = computed(() => task.value != null && task.value.status !== 'ACTIVE')

const inputPlaceholder = computed(() => {
  if (waiting.value?.type === 'FIELD' && waiting.value.field === 'temporal_choice') {
    const active = entries.value.flatMap((entry) => entry.ui?.blocks ?? []).find((block) =>
      block.type === 'interaction' && block.state === 'ACTIVE' && block.submit_action_id === waiting.value?.action_id)
    return active?.type === 'interaction' && active.interaction_type === 'text_input'
      ? active.fields[0]?.placeholder ?? '请按当前问题补充信息'
      : '请按当前问题补充信息'
  }
  if (waiting.value?.field === 'customer' && (waiting.value.type === 'FIELD' || waiting.value.type === 'OBJECT_SELECTION')) {
    const hasNewCustomer = (waiting.value.candidates ?? []).some((candidate) => candidate.id === 'new_customer')
    return hasNewCustomer
      ? '输入要存到的已有客户名称，或点击上方「新建客户」…'
      : '输入客户名称…'
  }
  if (waiting.value !== null) return '补充说明，或直接问别的问题…'
  return hasAnswered.value ? '继续追问，或换个问题…' : '随时记跟进、发会议纪要或问客户数据（不填下一步也可直接记录）...'
})

const EXPLICIT_ACTION_LABELS: Record<TaskKind, string> = {
  customer_activity: '记跟进',
  contact_create: '新建联系人',
  contact_supplement: '补充联系人',
  invoice_title_create: '新建开票抬头',
  deployment_create: '新建部署信息',
  opportunity_create: '新建商机',
  customer_create: '新建客户',
}

const explicitActionLabel = (kind: string): string => {
  const fromCapabilities = capabilities.value?.actions.find((item) => item.kind === kind)?.label
  return fromCapabilities ?? EXPLICIT_ACTION_LABELS[kind as TaskKind] ?? kind
}

const pushEntry = (
  role: 'user' | 'assistant',
  text: string,
  entryWaiting: TaskWaiting | null = null,
  replayed = false,
  attachments?: ConversationAttachmentRef[] | undefined,
  animateEnter = role === 'assistant' && !replayed,
  meta?: {
    explicitAction?: string | null | undefined
    records?: ConversationMessageRecord[] | undefined
  }
): void => {
  seq.value += 1
  entries.value.push(shallowReactive<ChatEntry>({
    id: seq.value, role, text, waiting: entryWaiting, replayed, animateEnter, at: new Date(), ownTask: task.value,
    ...(attachments !== undefined && attachments.length > 0
      ? { attachments: attachments.map((ref) => ({ ...ref, expired: false })) }
      : {}),
    ...(meta?.explicitAction !== undefined ? { explicitAction: meta.explicitAction } : {}),
    ...(meta?.records !== undefined ? { records: meta.records } : {}),
  }))
  if (role === 'user') scrollToBottomForce()
  else scrollIfPinned()
}

const scrollId = ref<HTMLElement | null>(null)
const {
  hasUnreadBelow,
  showScrollToBottom,
  onScroll,
  scrollIfPinned,
  scrollToBottomForce,
  scrollToLatestTurnOrBottom,
  preservePositionAcrossPrepend,
  captureScrollPosition,
  restoreScrollPosition,
} = useAssistantAutoScroll(scrollId, { isDisposed: () => disposed })

interface LiveStage {
  name: StageName
  status: 'pending' | 'running' | 'done' | 'failed' | 'awaiting'
  // Summed over segments when the stage runs in segments.
  ms?: number | undefined
  score?: number | undefined
  subject?: string | undefined
  segment?: StageSegment & { done: boolean } | undefined
}

// 步骤状态由右侧元信息表达，标题只说做什么；服务端给出 subject 时按实际对象命名。
const STAGE_LABELS: Record<StageName, (subject: string | undefined) => string> = {
  route: () => '理解输入',
  locate: () => '定位客户',
  context: () => '读取客户记录',
  judge: () => '比对未完成任务',
  propose: () => '生成后续建议',
  classify: () => '判断活动类型',
  structure: (subject) => `整理${subject ?? '活动内容'}`,
  quality_gate: () => '评估记录质量',
  write: (subject) => (subject === undefined ? '写入客户活动' : `保存${subject}`)
}
// 耗时取整秒；分段整理会超过一分钟，所以超过后显示到分。
const formatDuration = (ms: number): string => {
  const seconds = Math.max(1, Math.round(ms / 1000))
  if (seconds < 60) return `${seconds} 秒`
  return `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒`
}

type EpisodeSettlement = 'none' | 'failed' | 'unknown'
const processing = ref<{
  active: boolean
  stages: LiveStage[]
  startedAt: number
  episode: number
  baselineIds: string[]
  authoritativeWrite: boolean
  settlement: EpisodeSettlement
}>({
  active: false,
  stages: [],
  startedAt: 0,
  episode: 0,
  baselineIds: [],
  authoritativeWrite: false,
  settlement: 'none'
})
const serverMessageIds = (): string[] => entries.value.flatMap((entry) =>
  entry.serverId !== undefined && !entry.serverId.startsWith('current:') ? [entry.serverId] : [])
const startEpisode = (): void => {
  processing.value.episode += 1
  processing.value.baselineIds = serverMessageIds()
  processing.value.authoritativeWrite = false
  processing.value.settlement = 'none'
}
const streamingText = ref('')
const activeTurnId = ref<string | null>(null)
const activeStepStartedAt = ref<string | null>(null)
let streamAbortController: AbortController | null = null
let userStoppedStream = false
const stoppingTurn = ref(false)
const stoppedGeneration = shallowRef<{ text: string; partialText: string } | null>(null)
const stopWriteInProgressNotice = ref('')
const lastSubmittedText = ref('')

const resetProcessingEpisode = (): void => {
  processing.value.episode = 0
  processing.value.baselineIds = []
  processing.value.authoritativeWrite = false
  processing.value.settlement = 'none'
  processing.value.stages = []
  streamingText.value = ''
  activeStepStartedAt.value = null
  activeTurnId.value = null
}
const noteEpisodeFailure = (code: string | undefined): void => {
  if (processing.value.episode === 0 || processing.value.authoritativeWrite) return
  processing.value.settlement = code === 'UNKNOWN_COMMIT_RESULT' ? 'unknown' : 'failed'
}

const beginProcessing = (): void => {
  startEpisode()
  processing.value.active = true
  processing.value.stages = []
  processing.value.startedAt = Date.now()
  streamingText.value = ''
  activeStepStartedAt.value = null
  stoppedGeneration.value = null
  stopWriteInProgressNotice.value = ''
  userStoppedStream = false
}
const applyStageEvent = (event: StageEvent): void => {
  if (event.phase !== 'start' && event.phase !== 'done' && event.phase !== 'failed') return
  const stages = processing.value.stages
  let target = stages.find((item) => item.name === event.stage)
  if (target === undefined) {
    target = { name: event.stage, status: 'pending' }
    stages.push(target)
  }
  if (event.subject !== undefined) target.subject = event.subject
  const segment = event.segment
  if (event.phase === 'start') {
    target.status = 'running'
    activeStepStartedAt.value = event.step_started_at ?? new Date().toISOString()
    if (segment === undefined || segment.index === 1) target.ms = undefined
    target.score = undefined
    target.segment = segment === undefined ? undefined : { ...segment, done: false }
  } else if (event.phase === 'failed') {
    target.status = 'failed'
    target.segment = segment === undefined ? undefined : { ...segment, done: false }
    if (!stages.some((item) => item.status === 'running')) activeStepStartedAt.value = null
  } else if (segment === undefined) {
    target.status = 'done'
    target.ms = event.ms
    target.score = event.score
    target.segment = undefined
    if (!stages.some((item) => item.status === 'running')) activeStepStartedAt.value = null
  } else {
    // A finished segment before the last keeps the stage running.
    target.status = segment.index < segment.total ? 'running' : 'done'
    target.ms = (target.ms ?? 0) + (event.ms ?? 0)
    target.score = event.score
    target.segment = { ...segment, done: true }
    if (!stages.some((item) => item.status === 'running')) activeStepStartedAt.value = null
  }
  scrollIfPinned()
}
// Without a server-attributed stage, the stage still running is the one that stopped.
const markStageFailed = (stage: StageName | undefined): void => {
  for (const item of processing.value.stages) {
    if (stage === undefined ? item.status === 'running' : item.name === stage && item.status !== 'done') item.status = 'failed'
  }
}
const endProcessing = (): void => {
  // Keep stages. This also runs while recovery is still reading the turn.
  processing.value.active = false
  activeStepStartedAt.value = null
  activeTurnId.value = null
  streamAbortController = null
}
const processingHint = computed(() => {
  if (!processing.value.active) return ''
  return '内容已保存，可以离开本页，完成后会通知你。'
})
const pendingRequest = shallowRef<{ input: SubmitAssistantInput; targetId: string; displayText: string; turnId: string; cursor: number } | null>(null)
const processingRecovery = shallowRef<{ targetId: string; turnId: string; cursor: number } | null>(null)
const reprocessTarget = shallowRef<{ targetId: string; turnId: string; cursor: number } | null>(null)
const unknownResult = shallowRef<{ targetId: string; turnId: string; cursor: number; version: number; waiting: TaskWaiting | null } | null>(null)
// The bare conversation pending bit cannot identify or replace a fenced turn.
const suppressConversationResume = ref(false)
const canResumeConversation = computed(() => !suppressConversationResume.value && conversation.value?.has_pending_request === true)
const reconciliationRequired = computed(() => task.value?.status === 'ACTIVE'
  && (task.value.reconciliation_required === true || unknownResult.value !== null))
const recoveryNotice = ref('')
const autoRecovering = ref(false)
const reprocessAllowed = ref(false)

const captureUnknownResult = (targetId: string, turnId: string, cursor: number, snapshot = task.value): void => {
  if (task.value?.public_id !== targetId || task.value.status !== 'ACTIVE' || snapshot?.public_id !== targetId) return
  const previous = unknownResult.value
  if (previous?.targetId !== targetId) {
    unknownResult.value = { targetId, turnId, cursor, version: snapshot.version, waiting: task.value.waiting ?? snapshot.waiting ?? null }
  } else if (previous.turnId === '' && turnId !== '') {
    previous.turnId = turnId
    previous.cursor = cursor
    previous.version = Math.max(previous.version, snapshot.version)
  } else if (previous.turnId === turnId) {
    previous.version = Math.max(previous.version, snapshot.version)
    previous.cursor = Math.max(previous.cursor, cursor)
  }
  suppressConversationResume.value = true
  reprocessAllowed.value = false
  reprocessTarget.value = null
}

const clearUnknownResult = (targetId?: string): void => {
  if (targetId !== undefined && unknownResult.value !== null && unknownResult.value.targetId !== targetId) return
  unknownResult.value = null
  suppressConversationResume.value = false
  if (targetId !== undefined && pendingRequest.value?.targetId === targetId) pendingRequest.value = null
  if (processingRecovery.value === null) resultPending.value = false
}

const reconcileUnknownResult = (updated: AssistantTaskView | null): void => {
  const unresolved = unknownResult.value
  if (unresolved !== null && (updated?.public_id !== unresolved.targetId || updated.status !== 'ACTIVE')) {
    clearUnknownResult()
  }
  if (updated?.status !== 'ACTIVE') return
  if (updated.reconciliation_required === true) {
    if (unknownResult.value === null) captureUnknownResult(updated.public_id, updated.processing_turn_id ?? '', 0, updated)
    else unknownResult.value.version = Math.max(unknownResult.value.version, updated.version)
    return
  }
  if (unresolved === null || updated.public_id !== unresolved.targetId) return
  const wait = updated.waiting
  const restoredWait = typeof wait?.action_id === 'string' && wait.action_id.trim() !== ''
    && wait.expected_version === updated.version && unresolved.waiting?.action_id !== wait.action_id
  const followupTurn = typeof updated.processing_turn_id === 'string' && updated.processing_turn_id !== ''
    && updated.processing_turn_id !== unresolved.turnId
  const activityCommitted = updated.committed.some((receipt) => receipt.kind === 'customer_activity')
  if (updated.version > unresolved.version && updated.reconciliation_required === false
    && (restoredWait || followupTurn || activityCommitted)) {
    clearUnknownResult(updated.public_id)
  }
}
const processingInFlight = computed(() => processing.value.active || autoRecovering.value || processingRecovery.value !== null)
const showProcessCard = computed(() => processing.value.stages.length > 0
  && !(processing.value.authoritativeWrite && !processingInFlight.value))
const processChipStatus = computed((): 'processing' | 'updated' | null => {
  if (!showProcessCard.value) return null
  if (processingInFlight.value) return 'processing'
  if (processing.value.settlement === 'failed' || processing.value.settlement === 'unknown') return null
  return 'updated'
})
const seenEventKeys = new Set<string>()
const nextBackoffDelay = (delays: readonly number[], attempt: number): number =>
  delays[Math.min(attempt, delays.length - 1)] ?? delays[delays.length - 1] ?? 15_000

const recoveryWeakNetwork = ref(false)
let recoveryTimer: ReturnType<typeof setTimeout> | null = null
let recoveryToken = 0
let recoveryStarted = false

const stopAutoRecovery = (): void => {
  autoRecovering.value = false
  recoveryWeakNetwork.value = false
  if (recoveryTimer !== null) {
    clearTimeout(recoveryTimer)
    recoveryTimer = null
  }
}

type ReconcilePhase = 'idle' | 'checking' | 'unconfirmed'
const reconcilePhase = ref<ReconcilePhase>('idle')
const reconcileNotWrittenNotice = ref('')
let reconcileTimer: ReturnType<typeof setTimeout> | null = null
let reconcileToken = 0
let reconcileInFlight = false

const stopAutoReconcile = (resetPhase = true): void => {
  if (reconcileTimer !== null) {
    clearTimeout(reconcileTimer)
    reconcileTimer = null
  }
  if (resetPhase) reconcilePhase.value = 'idle'
}

// Only a dropped connection waits for online/visibility events; bounded server retries share the timer.
const offlineSyncNeeded = ref(false)
let loadRetryTimer: ReturnType<typeof setTimeout> | null = null
let loadRetryToken = 0

const stopLoadRetry = (): void => {
  loadRetryToken += 1
  offlineSyncNeeded.value = false
  if (loadRetryTimer !== null) {
    clearTimeout(loadRetryTimer)
    loadRetryTimer = null
  }
}

const autoResumingPending = ref(false)
const pendingResumeFailed = ref(false)
let autoResumeAttemptedVersion: number | null = null

const logRecovery = (action: string, data: Record<string, unknown>): void => {
  void import('@/utils/logger').then(({ logger }) => {
    logger.info('[SalesAssistant]', action, data)
  }).catch(() => undefined)
}

onUnmounted(() => {
  recoveryToken += 1
  reconcileToken += 1
  stopAutoRecovery()
  stopAutoReconcile(true)
  stopLoadRetry()
  streamAbortController?.abort()
  streamAbortController = null
})

const adoptProcessingTurn = (updated: AssistantTaskView): void => {
  if (updated.processing_turn_id != null && (updated.processing_turn_status === 'PENDING' || updated.processing_turn_status === 'RUNNING')) {
    const recovery = processingRecovery.value
    if (recovery === null || recovery.turnId !== updated.processing_turn_id || recovery.targetId !== updated.public_id) {
      processingRecovery.value = {
        targetId: updated.public_id,
        turnId: updated.processing_turn_id,
        cursor: 0
      }
    }
    resultPending.value = true
  } else if (processingRecovery.value?.targetId === updated.public_id) {
    processingRecovery.value = null
    resultPending.value = false
  }
  if (updated.reprocess_turn_id != null && updated.reprocess_turn_id !== '' && !reconciliationRequired.value) {
    reprocessAllowed.value = true
    const current = reprocessTarget.value
    reprocessTarget.value = {
      targetId: updated.public_id,
      turnId: updated.reprocess_turn_id,
      cursor: current?.turnId === updated.reprocess_turn_id ? current.cursor : 0
    }
  } else {
    reprocessAllowed.value = false
    reprocessTarget.value = null
  }
}

const resultPending = ref(false)

const rememberEvent = (turnId: string, seq: number | undefined): boolean => {
  if (turnId === '' || seq === undefined) return true
  const key = `${turnId}:${seq}`
  if (seenEventKeys.has(key)) return false
  seenEventKeys.add(key)
  return true
}

const applyTurnEvents = (turnId: string, events: AssistantTurn['events'], snapshot: AssistantTaskView): string | undefined => {
  let reply: string | undefined
  for (const event of events) {
    if (!rememberEvent(turnId, event.seq)) continue
    if (event.event === 'stage') {
      const stageEvent = parseStageEvent(event.data)
      if (stageEvent !== null) applyStageEvent(stageEvent)
    } else if (event.event === 'waiting' && typeof event.data['message'] === 'string') {
      reply = event.data['message']
    } else if (event.event === 'error') {
      const stage = StageNameSchema.safeParse(event.data['stage'])
      markStageFailed(stage.success ? stage.data : undefined)
      pushEntry('assistant', typeof event.data['message'] === 'string' ? event.data['message'] : '处理失败')
      const entry = entries.value[entries.value.length - 1]
      if (entry !== undefined) entry.outcome = 'failure'
      const code = typeof event.data['code'] === 'string' ? event.data['code'] : undefined
      noteEpisodeFailure(code)
      if (code === 'UNKNOWN_COMMIT_RESULT' && snapshot.reconciliation_required !== false) {
        captureUnknownResult(snapshot.public_id, turnId, event.seq, snapshot)
      }
      processing.value.active = false
    }
  }
  return reply
}

const readKnownTurn = async (pending: { targetId: string; turnId: string; cursor: number }): Promise<boolean> => {
  const navigation = navigationVersion
  const token = recoveryToken
  const previouslyFocused = task.value
  const turn = await assistantApi.getTurn(pending.targetId, pending.turnId, pending.cursor)
  if (disposed || navigation !== navigationVersion || token !== recoveryToken || task.value?.public_id !== pending.targetId
    || turn.turn_id !== pending.turnId || turn.task.public_id !== pending.targetId) return true
  const focused = task.value
  if (focused === null || turn.task.version < focused.version || (focused !== previouslyFocused && turn.task.version === focused.version)) {
    return processingRecovery.value?.turnId !== pending.turnId
  }
  if (focused.processing_turn_id != null && focused.processing_turn_id !== pending.turnId) return true
  if (processing.value.episode === 0) startEpisode()
  const seqs = turn.events.map((event) => event.seq)
  if (seqs.length > 0) pending.cursor = Math.max(pending.cursor, ...seqs)
  const reply = applyTurnEvents(pending.turnId, turn.events, turn.task)
  publishTask(turn.task, reply, turn.status === 'SUCCEEDED' && !turn.events.some((event) => event.event === 'error'))
  if (turn.reprocess_allowed && !reconciliationRequired.value && turn.task.reprocess_turn_id === pending.turnId) {
    reprocessAllowed.value = true
    reprocessTarget.value = { targetId: pending.targetId, turnId: pending.turnId, cursor: pending.cursor }
  } else if (reconciliationRequired.value) {
    reprocessAllowed.value = false
    reprocessTarget.value = null
  }
  if (turn.status === 'SUCCEEDED' || turn.status === 'FAILED') {
    const successor = processingRecovery.value !== null && processingRecovery.value.turnId !== pending.turnId
      ? processingRecovery.value
      : null
    if (successor === null) {
      processingRecovery.value = null
      resultPending.value = false
      recoveryNotice.value = ''
      stopAutoRecovery()
      if (pendingRequest.value?.targetId === pending.targetId && pendingRequest.value.turnId === pending.turnId) pendingRequest.value = null
    }
    logRecovery(turn.status === 'SUCCEEDED' ? 'recovery_success' : 'recovery_terminal', {
      task: pending.targetId, turn_id: pending.turnId, last_seq: pending.cursor, event_name: turn.status
    })
    return true
  }
  resultPending.value = true
  return false
}

const scheduleRecovery = (
  pending: { targetId: string; turnId: string; cursor: number },
  attempt = 0,
  weakNetwork = false
): void => {
  const token = recoveryToken
  autoRecovering.value = true
  recoveryWeakNetwork.value = weakNetwork
  if (weakNetwork) recoveryNotice.value = WEAK_NETWORK_NOTICE
  const delay = nextBackoffDelay(weakNetwork ? WEAK_NETWORK_DELAYS_MS : RECOVERY_POLL_DELAYS_MS, attempt)
  recoveryTimer = setTimeout(() => {
    void (async (): Promise<void> => {
      if (disposed || token !== recoveryToken || processingRecovery.value?.turnId !== pending.turnId) return
      try {
        const cursorBefore = pending.cursor
        const done = await readKnownTurn(pending)
        if (disposed || token !== recoveryToken) return
        recoveryWeakNetwork.value = false
        if (recoveryNotice.value === WEAK_NETWORK_NOTICE) recoveryNotice.value = '已受理，正在确认处理结果'
        await refreshConversation()
        if (disposed || token !== recoveryToken) return
        if (reconciliationRequired.value) {
          stopAutoRecovery()
          return
        }
        const successor = processingRecovery.value
        if (successor === null) {
          stopAutoRecovery()
          return
        }
        if (successor.turnId !== pending.turnId) {
          await startAutoRecovery(successor, '已受理，正在确认处理结果')
          return
        }
        if (done) return
        const nextAttempt = pending.cursor > cursorBefore ? 0 : attempt + 1
        scheduleRecovery(pending, nextAttempt, false)
      } catch (error) {
        if (disposed || token !== recoveryToken) return
        logRecovery(error instanceof ZodError ? 'recovery_parse_failed' : 'recovery_read_failed', {
          task: pending.targetId, turn_id: pending.turnId, last_seq: pending.cursor, event_name: 'turn'
        })
        scheduleRecovery(pending, weakNetwork ? attempt + 1 : 0, true)
      }
    })()
  }, delay)
}

const startAutoRecovery = async (
  pending: { targetId: string; turnId: string; cursor: number },
  notice: string
): Promise<void> => {
  recoveryStarted = true
  recoveryToken += 1
  stopAutoRecovery()
  processingRecovery.value = pending
  recoveryNotice.value = notice
  resultPending.value = true
  autoRecovering.value = true
  const token = recoveryToken
  try {
    const done = await readKnownTurn(pending)
    if (token !== recoveryToken || disposed) return
    await refreshConversation()
    if (token !== recoveryToken || disposed) return
    if (reconciliationRequired.value) {
      stopAutoRecovery()
      return
    }
    const successor = processingRecovery.value
    if (successor !== null && successor.turnId !== pending.turnId) {
      await startAutoRecovery(successor, notice)
      return
    }
    if (!done && successor?.turnId === pending.turnId) scheduleRecovery(pending, 0, false)
    else stopAutoRecovery()
  } catch (error) {
    if (token !== recoveryToken || disposed) return
    logRecovery(error instanceof ZodError ? 'recovery_parse_failed' : 'recovery_read_failed', {
      task: pending.targetId, turn_id: pending.turnId, last_seq: pending.cursor, event_name: 'turn'
    })
    scheduleRecovery(pending, 0, true)
  }
}

const recoverProcessingTurn = async (): Promise<void> => {
  const pending = processingRecovery.value
  if (pending === null) return
  await startAutoRecovery(pending, '已受理，正在确认处理结果')
}

const publishTask = (updated: AssistantTaskView, message?: string, allowCompletion = true): void => {
  if (disposed || updated === undefined || (task.value !== null && task.value.public_id !== updated.public_id)) return
  if (task.value !== null && updated.version < task.value.version) return
  const previous = task.value
  const hadActivity = previous?.committed.some((receipt) => receipt.kind === 'customer_activity') ?? false
  const activityWritten = !hadActivity && updated.committed.some((receipt) => receipt.kind === 'customer_activity')
  const dispositionChanged = updated.status === 'COMPLETED' && updated.follow_up_disposition != null
    && JSON.stringify(updated.follow_up_disposition) !== JSON.stringify(previous?.follow_up_disposition)
  const proposalUnavailable = updated.proposal_outcome != null
  const completed = allowCompletion && updated.status === 'COMPLETED' && updated.waiting == null
    && !proposalUnavailable
    && updated.processing_turn_status !== 'FAILED' && conversation.value?.pending_choice == null
  task.value = updated
  reconcileUnknownResult(updated)
  adoptProcessingTurn(updated)
  const prompt = updated.waiting?.prompt ?? ''
  const reply = message ?? prompt
  const dispositionAnchor = dispositionChanged && updated.follow_up_disposition != null
    ? entries.value.find((entry) => {
      const projection = dispositionProjection(entry)
      return entry.role === 'assistant'
        && projection?.task_public_id === updated.public_id
        && projection.batch_id === updated.follow_up_disposition?.batch_id
    })
    : undefined
  // 先查再写 (CRM-296): the card of a task this answer nominated belongs inside that answer message.
  // Only the server projects the two together, so the first wait re-reads instead of pushing a second card.
  const mergedWriteAnchor = updated.waiting != null
    ? entries.value.find((entry) => entry.mergedWriteCard === true && entry.ownTask?.public_id === updated.public_id && entry.waiting == null)
    : undefined
  if (mergedWriteAnchor !== undefined) {
    void refreshConversation()
  } else if (proposalUnavailable) {
    // The conversation read model owns the warning envelope, including on recovery.
    void refreshConversation()
  } else if (dispositionAnchor !== undefined) {
    dispositionAnchor.ownTask = dispositionAnchor.ownTask != null
      ? {
        ...dispositionAnchor.ownTask,
        follow_up_disposition: updated.follow_up_disposition,
        status: updated.status,
        waiting: updated.waiting,
      }
      : updated
    dispositionAnchor.waiting = updated.waiting ?? null
    if (reply !== '') dispositionAnchor.text = reply
    dispositionAnchor.outcome = 'follow_up_disposition'
  } else if (reply !== '' && (!completed || activityWritten || dispositionChanged)) {
    pushEntry('assistant', reply, updated.waiting ?? null)
    const entry = entries.value[entries.value.length - 1]
    if (entry !== undefined && entry.waiting === null) {
      if (dispositionChanged) entry.outcome = 'follow_up_disposition'
      else if (activityWritten) entry.outcome = 'activity_written'
    }
  }
  if (completed && !entries.value.some((entry) => entry.outcome === 'task_completed' && entry.ownTask?.public_id === updated.public_id)) {
    pushEntry('assistant', '已处理完成')
    const entry = entries.value[entries.value.length - 1]
    if (entry !== undefined) {
      entry.serverId = `current:completion:${updated.public_id}`
      entry.outcome = 'task_completed'
    }
  }
  emit('task-updated', updated, reply)
  recomputeProjectionCoverage()
}
const runPrepared = async (prepared: NonNullable<ConversationReply['submission']>, displayText: string): Promise<void> => {
  const navigation = navigationVersion
  const targetId = prepared.task_public_id
  if (disposed || reconciliationRequired.value || task.value?.public_id !== targetId || task.value.status !== 'ACTIVE'
    || (task.value.processing_turn_id != null && task.value.processing_turn_id !== prepared.turn_id)) return
  const request: SubmitAssistantInput = {
    kind: prepared.input.kind, text: prepared.input.text ?? undefined, choice: prepared.input.choice ?? undefined,
    client_request_id: prepared.input.client_request_id, action_id: prepared.input.action_id ?? undefined,
    expected_version: prepared.input.expected_version ?? undefined,
    ...(prepared.input.values != null ? { values: prepared.input.values } : {}),
    ...(prepared.input.form_revision != null ? { form_revision: prepared.input.form_revision } : {}),
    ...(prepared.input.choices != null ? { choices: prepared.input.choices } : {}),
    ...(prepared.input.suppress_week != null ? { suppress_week: prepared.input.suppress_week } : {}),
    ...(prepared.input.reason != null ? { reason: prepared.input.reason } : {})
  }
  submitting.value = true
  processingRecovery.value = null
  recoveryStarted = false
  try {
    resultPending.value = false
    const pending = { input: request, targetId, displayText, turnId: prepared.turn_id, cursor: 0 }
    pendingRequest.value = pending
    beginProcessing()
    activeTurnId.value = prepared.turn_id
    const controller = new AbortController()
    streamAbortController = controller
    const active = (): boolean => !disposed && navigation === navigationVersion && pendingRequest.value === pending
    const acceptsStreamEvent = (): boolean => active() && task.value?.public_id === targetId && task.value.status === 'ACTIVE'
      && (task.value.processing_turn_id == null || task.value.processing_turn_id === prepared.turn_id)
    let turnId = prepared.turn_id
    let cursor = 0
    let delivered = false
    let disconnected = false
    let failed = false
    let terminalInvalid = false
    await submitInputStream(targetId, request, {
      onAccepted: (id, seq) => {
        if (!acceptsStreamEvent() || id !== prepared.turn_id) return
        turnId = id
        activeTurnId.value = id
        cursor = Math.max(cursor, seq ?? 0)
        rememberEvent(id, seq)
        if (pendingRequest.value !== null) { pendingRequest.value.turnId = id; pendingRequest.value.cursor = cursor }
      },
      onStage: (event) => {
        if (!acceptsStreamEvent()) return
        cursor = Math.max(cursor, event.seq ?? 0)
        rememberEvent(turnId, event.seq)
        if (pendingRequest.value !== null) pendingRequest.value.cursor = cursor
        applyStageEvent(event)
      },
      onTextDelta: (event) => {
        if (!acceptsStreamEvent()) return
        cursor = Math.max(cursor, event.seq)
        rememberEvent(turnId, event.seq)
        if (pendingRequest.value !== null) pendingRequest.value.cursor = cursor
        streamingText.value += event.delta
        scrollIfPinned()
      },
      onWaiting: (data) => {
        if (!acceptsStreamEvent()) return
        delivered = true
        streamingText.value = ''
        cursor = Math.max(cursor, data.seq ?? 0)
        publishTask(data.task, data.message, !failed)
      },
      onError: (event) => {
        if (!acceptsStreamEvent()) return
        delivered = true
        failed = true
        streamingText.value = ''
        cursor = Math.max(cursor, event.seq ?? 0)
        markStageFailed(event.stage)
        pushEntry('assistant', event.message)
        const entry = entries.value[entries.value.length - 1]
        if (entry !== undefined) entry.outcome = 'failure'
        noteEpisodeFailure(event.code)
        processing.value.active = false
        if (event.code === 'UNKNOWN_COMMIT_RESULT') {
          rememberEvent(turnId, event.seq)
          captureUnknownResult(targetId, turnId, cursor)
        }
      },
      onNetworkLost: () => { if (active() && !userStoppedStream) disconnected = true },
      onTerminalInvalid: () => { if (active()) terminalInvalid = true }
    }, { signal: controller.signal })
    if (!active() || userStoppedStream) return
    if (!delivered && !disconnected && turnId !== '') {
      try {
        const previouslyFocused = task.value
        const turn = await assistantApi.getTurn(targetId, turnId, cursor)
        if (!active()) return
        const focused = task.value
        if (focused !== null && turn.turn_id === turnId && turn.task.public_id === targetId
          && (focused.processing_turn_id == null || focused.processing_turn_id === turnId)
          && (turn.task.version > focused.version || (focused === previouslyFocused && turn.task.version === focused.version))) {
          cursor = Math.max(cursor, ...turn.events.map((event) => event.seq))
          applyTurnEvents(turnId, turn.events, turn.task)
          if (turn.status === 'SUCCEEDED' || turn.status === 'FAILED') {
            publishTask(turn.task, undefined, turn.status === 'SUCCEEDED' && !turn.events.some((event) => event.event === 'error'))
            delivered = true
          }
        }
      } catch {
        // Fall through to durable GET recovery.
      }
    }
    if (!active()) return
    if ((disconnected || !delivered) && turnId !== '') {
      pending.cursor = cursor
      const notice = terminalInvalid ? '处理结果暂时无法显示，正在重新读取。' : '已受理，正在确认处理结果'
      await startAutoRecovery(processingRecovery.value ?? pending, notice)
    } else if (disconnected || !delivered) {
      resultPending.value = true
      try {
        const latest = await assistantApi.getTask(targetId)
        if (!active()) return
        if (latest.public_id !== targetId) return
        publishTask(latest)
        if (processingRecovery.value !== null) await startAutoRecovery(processingRecovery.value, '已受理，正在确认处理结果')
      } catch {
        if (active()) resultPending.value = true
      }
    }
    if (!active()) return
    if (!resultPending.value) pendingRequest.value = null
    await refreshConversation()
  } catch {
    if (disposed || navigation !== navigationVersion) return
    // The turn was already accepted; read it back instead of surfacing transport errors.
    resultPending.value = true
    processingRecovery.value ??= { targetId, turnId: prepared.turn_id, cursor: 0 }
  } finally {
    if (navigation === navigationVersion) {
      endProcessing()
      submitting.value = false
      if (!recoveryStarted && processingRecovery.value !== null && !autoRecovering.value) await recoverProcessingTurn()
    }
  }
}

const submitText = async (): Promise<void> => {
  const text = inputText.value.trim()
  if ((!text && pendingAttachments.value.length === 0 && !canSubmitWithAction.value) || sendingText.value || loadingConversation.value || busy.value || conversation.value === null) return
  reconcileNotWrittenNotice.value = ''
  stopWriteInProgressNotice.value = ''
  stoppedGeneration.value = null
  attachmentError.value = ''
  closeMentionPopover()
  closeSlashPopover()
  if (isMobileViewport.value) mobileComposerExpanded.value = false
  sendingText.value = true
  try {
    if (explicitNone.value && waiting.value?.type === 'FIELD' && waiting.value.field === 'next_action') {
      explicitNone.value = false
      await submit({ kind: 'submit_field', choice: 'EXPLICITLY_NONE', text }, waiting.value)
      return
    }
    explicitNone.value = false
    let uploadedAttachments: ConversationAttachmentRef[] = []
    if (pendingAttachments.value.length > 0) {
      try {
        uploadedAttachments = await uploadPendingAttachments()
      } catch {
        attachmentError.value = '图片上传失败，请重试。'
        return
      }
    }
    lastSubmittedText.value = text
    unacceptedText.value = text
    const picks = mentionedRecords.value
    const action = selectedAction.value
    const attachments = pendingAttachments.value
    const displayText = text || (action !== null ? `/${action.label}` : '')
    // A manual `@` pick outranks the record carried in from the page for the same kind.
    const carried = pageContextRecord.value
    const carriedNotPicked = carried !== null && !picks.some((pick) => pick.kind === carried.kind)
    const records: ConversationRecordRef[] = [
      ...picks.map((pick) => ({ kind: pick.kind, id: pick.id, source: 'mention' as const })),
      ...(carriedNotPicked && carried !== null ? [{ kind: carried.kind, id: carried.id, source: 'page' as const }] : [])
    ]
    const shownRecords = carriedNotPicked && carried !== null ? [...picks, carried] : picks
    const fingerprint = `text:${text}:${records.map((record) => `${record.kind}:${record.id}`).join(',')}:${action?.kind ?? ''}:${attachments.map((a) => a.file_name).join(',')}`
    const request = {
      text,
      client_request_id: requestKey(fingerprint),
      conversation_id: conversation.value.public_id,
      expected_version: conversation.value.version,
      ...(records.length > 0 ? { records } : {}),
      ...(uploadedAttachments.length > 0 ? { attachments: uploadedAttachments } : {}),
      ...(action !== null ? { explicit_action: action.kind } : {}),
    }
    if (typeof window.URL.createObjectURL === 'function') {
      for (const item of attachments) {
        if (item.uploaded !== null && attachmentPreviewUrls.value[item.uploaded.file_url] === undefined) {
          registerAttachmentPreviewUrl(item.uploaded.file_url, window.URL.createObjectURL(item.file))
        }
      }
    }
    pushEntry('user', text, null, false, uploadedAttachments, false, {
      explicitAction: action?.kind ?? null,
      records: shownRecords.map((pick) => ({ kind: pick.kind, id: pick.id, name: pick.name })),
    })
    inputText.value = ''
    mentionedRecords.value = []
    selectedAction.value = null
    pendingAttachments.value = []
    clearStoredDraft()
    await dispatchConversationStream(request, displayText, {
      key: request.client_request_id,
      fingerprint,
      cardNotice: false,
      onNotSaved: () => {
        restoreUnacceptedText()
        if (picks.length > 0 && mentionedRecords.value.length === 0) mentionedRecords.value = picks
        if (action !== null && selectedAction.value === null) selectedAction.value = action
        if (attachments.length > 0 && pendingAttachments.value.length === 0) pendingAttachments.value = attachments
      }
    })
  } finally {
    sendingText.value = false
  }
}

const onInputEnter = (event: KeyboardEvent): void => {
  // 中文等 IME 组合态按 Enter 选词时不拦截、不触发发送
  if (event.isComposing || event.keyCode === 229) return
  event.preventDefault()
  void submitText()
}

const onComposerKeydown = (event: KeyboardEvent): void => {
  if (slashOpen.value) {
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      if (filteredSlashActions.value.length > 0) {
        slashActiveIndex.value = (slashActiveIndex.value + 1) % filteredSlashActions.value.length
      }
      return
    }
    if (event.key === 'ArrowUp') {
      event.preventDefault()
      if (filteredSlashActions.value.length > 0) {
        slashActiveIndex.value = (slashActiveIndex.value - 1 + filteredSlashActions.value.length) % filteredSlashActions.value.length
      }
      return
    }
    if ((event.key === 'Enter' || event.keyCode === 13) && !event.isComposing && event.keyCode !== 229) {
      event.preventDefault()
      const selected = filteredSlashActions.value[slashActiveIndex.value]
      if (selected !== undefined) selectSlashAction(selected)
      return
    }
    if (event.key === 'Escape') {
      event.preventDefault()
      closeSlashPopover()
      return
    }
  }
  if (mentionOpen.value) {
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      if (mentionResults.value.length > 0) {
        mentionActiveIndex.value = (mentionActiveIndex.value + 1) % mentionResults.value.length
      }
      return
    }
    if (event.key === 'ArrowUp') {
      event.preventDefault()
      if (mentionResults.value.length > 0) {
        mentionActiveIndex.value = (mentionActiveIndex.value - 1 + mentionResults.value.length) % mentionResults.value.length
      }
      return
    }
    if ((event.key === 'Enter' || event.keyCode === 13) && !event.isComposing && event.keyCode !== 229) {
      event.preventDefault()
      const selected = mentionResults.value[mentionActiveIndex.value]
      if (selected !== undefined) selectMentionRecord(selected)
      return
    }
    if (event.key === 'Escape') {
      event.preventDefault()
      closeMentionPopover()
      return
    }
  }
  if (event.key === 'Escape' && isMobileComposerExpanded.value) {
    event.preventDefault()
    collapseMobileComposer()
    return
  }
  if ((event.key === 'Enter' || event.keyCode === 13) && !event.shiftKey && !event.ctrlKey && !event.metaKey && !event.altKey) {
    onInputEnter(event)
  }
}

interface SubmitOptions {
  reuseClientRequestId?: string | null | undefined
  block?: InteractionBlock | undefined
}

const submit = async (
  input: SubmitAssistantInput,
  source: TaskWaiting | null = null,
  options: SubmitOptions = {}
): Promise<boolean> => {
  if (busy.value || task.value === null || conversation.value === null) return false
  reconcileNotWrittenNotice.value = ''
  if (source !== null && !isSameWait(source, task.value.waiting)) return false
  const actionId = source?.action_id ?? null
  const fingerprint = `command:${task.value.public_id}:${actionId ?? ''}:${JSON.stringify(input)}`
  const clientRequestId = options.reuseClientRequestId ?? requestKey(fingerprint)
  const displayText = assistantCommandReplyLabel(input, source, {
    block: options.block,
    profileProposals: task.value.profile_proposals
  })
  const choice = typeof input.choice === 'string' ? input.choice : null
  const noticeKey = choice === null ? null : cardNoticeKey(source)
  const payload: SubmitAssistantInput = { ...input, client_request_id: clientRequestId,
    action_id: source?.action_id ?? undefined, expected_version: source?.expected_version ?? undefined }
  const request = { conversation_id: conversation.value.public_id, task_public_id: task.value.public_id, input: payload, expected_version: conversation.value.version }
  if (noticeKey !== null) clearCardNotice(noticeKey)
  pushEntry('user', displayText)
  inputText.value = ''
  const onNotSaved = (): void => {
    releaseAction(actionId)
    // The card cannot show this itself: the server confirmed the choice was never saved.
    if (noticeKey !== null && choice !== null) interactionNotices.value[noticeKey] = { kind: 'failed', choice, clientRequestId }
  }
  holdAction(actionId)
  const dispatched = await dispatchConversation(() => assistantApi.conversationCommand(request), displayText, {
    key: clientRequestId, fingerprint, cardNotice: noticeKey !== null && choice !== null, onNotSaved,
    onAccepted: () => { releaseAction(actionId) }
  })
  const outcome = dispatched.outcome
  // An unconfirmed send keeps its card held until 「查看结果」 settles it.
  if (outcome !== 'unconfirmed') releaseAction(actionId)
  if (noticeKey !== null && choice !== null) {
    // The card was already handled elsewhere. An out-of-range choice is not stale.
    if (outcome === 'conflict') {
      if (historyError.value === SESSION_UPDATED_MESSAGE) historyError.value = ''
      interactionNotices.value[noticeKey] = dispatched.detail.includes(OUT_OF_RANGE_KIND)
        ? { kind: 'invalid' }
        : { kind: 'expired' }
    }
  }
  return true
}

const retryRootFailure = async (entry: ChatEntry, actionId: string): Promise<void> => {
  if (submitting.value || resultPending.value || reconciliationRequired.value || conversation.value === null) return
  if (entry.role !== 'assistant' || entry.serverId === undefined || !entry.serverId.endsWith(':reply')) return
  const entryId = entry.serverId.slice(0, -':reply'.length)
  if (actionId !== `retry:${entryId}`) return
  const message = conversation.value.messages.find((item) => item.id === entry.serverId)
  const action = message?.ui?.suggested_actions.find((item) => item.action_id === actionId)
  if (action === undefined || action.type !== 'retry') return
  const navigation = navigationVersion
  const requestOrder = ++viewRequestSequence
  submitting.value = true
  routing.value = true
  try {
    const response = await assistantApi.retryConversationEntry(entryId, conversation.value.public_id, conversation.value.version)
    if (disposed || navigation !== navigationVersion || !applyConversation(response.conversation, false, requestOrder)) return
    routing.value = false
    if (response.submission !== null) await runPrepared(response.submission, '')
    else resultPending.value = false
  } catch (error) {
    if (disposed || navigation !== navigationVersion) return
    if (isAxiosError(error) && error.response?.status === 409) {
      resultPending.value = false
      await refreshConversation()
      if (disposed || navigation !== navigationVersion) return
      if (historyError.value === '') {
        historyError.value = SESSION_UPDATED_MESSAGE
      }
      return
    }
    await refreshConversation()
    if (disposed || navigation !== navigationVersion) return
    resultPending.value = canResumeConversation.value && !reconciliationRequired.value
  } finally {
    if (!disposed && navigation === navigationVersion) { routing.value = false; submitting.value = false }
  }
}

const restoreUnacceptedText = (): void => {
  if (unacceptedText.value !== '') inputText.value = unacceptedText.value
  unacceptedText.value = ''
}

/** One read of what the server knows about the lost send; null means ask again later. */
const readLostSend = async (lost: LostSend): Promise<CommandOutcome | null> => {
  const order = ++viewRequestSequence
  let status: ConversationRequestStatus
  try {
    status = await assistantApi.conversationRequestStatus(lost.key, activeConversationId())
  } catch {
    return null
  }
  if (disposed || lostSend.value?.key !== lost.key) return 'explicit'
  if (status.state === 'none' || status.state === 'not_saved') {
    lostSend.value = { ...lost, phase: 'not_saved' }
    resultPending.value = false
    applyConversation(status.conversation, false, order)
    lost.onNotSaved()
    return 'not_saved'
  }
  applyConversation(status.conversation, false, order)
  // Still routing with no turn to follow yet: keep asking.
  if (status.state === 'running' && processingRecovery.value === null) return null
  lostSend.value = null
  lost.onAccepted?.()
  if (processingRecovery.value !== null) void recoverProcessingTurn()
  else if (!canResumeConversation.value) resultPending.value = false
  return 'accepted'
}

const confirmLostSend = async (lost: LostSend): Promise<CommandOutcome> => {
  for (const delay of LOST_SEND_DELAYS_MS) {
    await new Promise<void>((resolve) => { window.setTimeout(resolve, delay) })
    if (disposed || lostSend.value?.key !== lost.key) return 'explicit'
    const settled = await readLostSend(lost)
    if (settled !== null) return settled
  }
  if (disposed || lostSend.value?.key !== lost.key) return 'explicit'
  lostSend.value = { ...lost, phase: 'unconfirmed' }
  return 'unconfirmed'
}

/** 「查看结果」: ask once more; never resend. */
const checkLostSend = async (): Promise<void> => {
  const lost = lostSend.value
  if (lost === null || lost.phase !== 'unconfirmed' || submitting.value) return
  submitting.value = true
  const checking: LostSend = { ...lost, phase: 'checking' }
  lostSend.value = checking
  try {
    const settled = await readLostSend(checking)
    if (settled === null && lostSend.value?.key === lost.key) lostSend.value = { ...lost, phase: 'unconfirmed' }
  } finally {
    if (!disposed) submitting.value = false
  }
}

const dispatchConversation = async (
  send: () => Promise<ConversationReply>,
  displayText: string,
  keyed: KeyedSend | null = null
): Promise<CommandDispatch> => {
  if (disposed || submitting.value || reconciliationRequired.value || lostSendBlocking.value) return { outcome: 'explicit', detail: '' }
  const navigation = navigationVersion
  const requestOrder = ++viewRequestSequence
  submitting.value = true
  routing.value = true
  lostSend.value = null
  try {
    const response = await send()
    if (disposed || navigation !== navigationVersion) return { outcome: 'accepted', detail: '' }
    unacceptedText.value = ''
    if (!applyConversation(response.conversation, false, requestOrder)) return { outcome: 'explicit', detail: '' }
    routing.value = false
    if (response.submission !== null) {
      if (reconciliationRequired.value) return { outcome: 'accepted', detail: '' }
      await runPrepared(response.submission, displayText)
    } else if (processingRecovery.value === null) resultPending.value = false
    return { outcome: 'accepted', detail: '' }
  } catch (error) {
    if (disposed || navigation !== navigationVersion || reconciliationRequired.value) return { outcome: 'explicit', detail: '' }
    const failure = explicitCommandFailure(error)
    if (failure !== null) {
      // A rejected command must not stay replayable or look still in progress.
      resultPending.value = false
      if (failure === 'conflict') {
        const explained = keyed?.onRejected?.(error) === true
        await refreshConversation()
        if (disposed || navigation !== navigationVersion) return { outcome: 'conflict', detail: conflictDetail(error) }
        if (conversation.value?.has_pending_request !== true) restoreUnacceptedText()
        if (!explained) historyError.value = SESSION_UPDATED_MESSAGE
      } else {
        restoreUnacceptedText()
        historyError.value = failure === 'auth' ? LOGIN_EXPIRED_MESSAGE : REJECTED_SUBMIT_MESSAGE
      }
      return { outcome: failure === 'conflict' ? 'conflict' : 'explicit', detail: conflictDetail(error) }
    }
    if (keyed === null) {
      // Unkeyed sends (focus, resume) change nothing twice; just show the server's current view.
      await refreshConversation()
      return { outcome: 'explicit', detail: '' }
    }
    // Timeout or dropped connection: the server may or may not have saved it. Ask, never resend.
    const lost: LostSend = { ...keyed, phase: 'checking' }
    lostSend.value = lost
    routing.value = false
    return { outcome: await confirmLostSend(lost), detail: '' }
  } finally {
    if (!disposed && navigation === navigationVersion) { routing.value = false; submitting.value = false }
  }
}

const dispatchConversationStream = async (
  request: {
    text: string
    client_request_id: string
    conversation_id: string
    expected_version: number
    records?: ConversationRecordRef[] | undefined
    attachments?: ConversationAttachmentRef[] | undefined
    explicit_action?: string | null | undefined
  },
  displayText: string,
  keyed: KeyedSend
): Promise<CommandDispatch> => {
  if (disposed || submitting.value || reconciliationRequired.value || lostSendBlocking.value) return { outcome: 'explicit', detail: '' }
  if (assistantApi.conversationTextStream === undefined) {
    return dispatchConversation(() => assistantApi.conversationText(request), displayText, keyed)
  }
  const navigation = navigationVersion
  const requestOrder = ++viewRequestSequence
  submitting.value = true
  routing.value = true
  lostSend.value = null
  activeLoopEntryId.value = null
  liveLoopProcess.value = null
  const loopController = new AbortController()
  loopAbortController = loopController
  const streamState: {
    reply: ConversationReply | null
    error: { code: string; message: string } | null
  } = { reply: null, error: null }
  try {
    await assistantApi.conversationTextStream(
      request,
      {
        onAccepted: (entryId) => { activeLoopEntryId.value = entryId },
        onProcess: (block) => {
          if (block.type === 'process') liveLoopProcess.value = block
        },
        onReply: (value) => { streamState.reply = value },
        onError: (code, message) => { streamState.error = { code, message } }
      },
      { signal: loopController.signal }
    )
    const reply = streamState.reply as ConversationReply | null
    const streamError = streamState.error as { code: string; message: string } | null
    if (disposed || navigation !== navigationVersion) return { outcome: 'accepted', detail: '' }
    if (reply !== null) {
      unacceptedText.value = ''
      if (!applyConversation(reply.conversation, false, requestOrder)) return { outcome: 'explicit', detail: '' }
      routing.value = false
      if (reply.submission !== null) await runPrepared(reply.submission, displayText)
      else if (processingRecovery.value === null) resultPending.value = false
      return { outcome: 'accepted', detail: '' }
    }
    if (streamError !== null) {
      if (streamError.code === 'CONFLICT') {
        await refreshConversation()
        if (conversation.value?.has_pending_request !== true) restoreUnacceptedText()
        historyError.value = SESSION_UPDATED_MESSAGE
        return { outcome: 'conflict', detail: streamError.message }
      }
      restoreUnacceptedText()
      historyError.value = REJECTED_SUBMIT_MESSAGE
      return { outcome: 'explicit', detail: streamError.message }
    }
    const lost: LostSend = { ...keyed, phase: 'checking' }
    lostSend.value = lost
    routing.value = false
    return { outcome: await confirmLostSend(lost), detail: '' }
  } finally {
    activeLoopEntryId.value = null
    liveLoopProcess.value = null
    loopAbortController = null
    if (!disposed && navigation === navigationVersion) {
      routing.value = false
      submitting.value = false
    }
  }
}

const chooseBoundary = async (entry: ChatEntry, choice: 'CONTINUE' | 'NEW'): Promise<void> => {
  const boundary = entry.boundary
  if (!boundary || conversation.value?.pending_choice?.entry_id !== boundary.entry_id || busy.value) return
  const fingerprint = `choice:${boundary.entry_id}:${choice}`
  const request = { conversation_id: conversation.value.public_id, entry_id: boundary.entry_id, choice, expected_version: conversation.value.version, client_request_id: requestKey(fingerprint) }
  await dispatchConversation(() => assistantApi.conversationChoice(request), choice === 'CONTINUE' ? '接着刚才' : '另记一件', {
    key: request.client_request_id, fingerprint, cardNotice: false, onNotSaved: () => undefined
  })
}

const cancelTask = async (source: TaskWaiting | null = waiting.value): Promise<void> => {
  if (busy.value) return
  const pending = conversation.value?.pending_choice
  if (pending && conversation.value) {
    const fingerprint = `choice:${pending.entry_id}:CANCEL`
    const request = { conversation_id: conversation.value.public_id, entry_id: pending.entry_id, choice: 'CANCEL' as const, expected_version: conversation.value.version, client_request_id: requestKey(fingerprint) }
    await dispatchConversation(() => assistantApi.conversationChoice(request), '算了，不记了', {
      key: request.client_request_id, fingerprint, cardNotice: false, onNotSaved: () => undefined
    })
    return
  }
  await submit({ kind: 'cancel' }, source)
}

// 「待补充」: parked direct-create drafts other than the one on screen.
const pendingDrafts = ref<PendingEntityDraft[]>([])
const visiblePendingDrafts = computed(() => pendingDrafts.value.filter((draft) => draft.public_id !== task.value?.public_id))
let pendingDraftsRequest = 0
const loadPendingDrafts = async (): Promise<void> => {
  const order = ++pendingDraftsRequest
  try {
    const drafts = await assistantApi.pendingDrafts()
    if (!disposed && order === pendingDraftsRequest) pendingDrafts.value = drafts
  } catch {
    // The list is a shortcut; the conversation itself stays usable without it.
  }
}
watch(() => conversation.value?.version, (version) => {
  if (version !== undefined) {
    void loadPendingDrafts()
  }
})

const handlePagination = async (actionId: string): Promise<void> => {
  if (disposed || busy.value || conversation.value === null || actionId.trim() === '') return
  const fingerprint = `pagination:${actionId}`
  const request = {
    conversation_id: conversation.value.public_id,
    action_id: actionId,
    expected_version: conversation.value.version,
    client_request_id: requestKey(fingerprint),
  }
  const result = await dispatchConversation(() => assistantApi.conversationPagination(request), '', {
    key: request.client_request_id,
    fingerprint,
    cardNotice: false,
    onNotSaved: () => undefined,
  })
  if (result.outcome === 'accepted') scrollToBottomForce(true)
}

const handleRefinement = async (actionId: string): Promise<void> => {
  if (disposed || busy.value || conversation.value === null || actionId.trim() === '') return
  const fingerprint = `refinement:${actionId}`
  const request = {
    conversation_id: conversation.value.public_id,
    action_id: actionId,
    expected_version: conversation.value.version,
    client_request_id: requestKey(fingerprint),
  }
  const result = await dispatchConversation(() => assistantApi.conversationRefinement(request), '', {
    key: request.client_request_id,
    fingerprint,
    cardNotice: false,
    onNotSaved: () => undefined,
  })
  if (result.outcome === 'accepted') scrollToBottomForce(true)
}

/** The 409 codes the clarification endpoint returns for a card that can no longer be chosen. */
const rejectionCode = (error: unknown): string => {
  if (!isAxiosError(error)) return ''
  const data: unknown = error.response?.data
  const detail: unknown = data !== null && typeof data === 'object' && 'detail' in data ? data.detail : null
  return detail !== null && typeof detail === 'object' && 'code' in detail && typeof detail.code === 'string'
    ? detail.code
    : ''
}

const handleClarification = async (submitActionId: string, value: string): Promise<void> => {
  if (disposed || busy.value || conversation.value === null || submitActionId.trim() === '' || value.trim() === '') return
  const fingerprint = `clarification:${submitActionId}:${value}`
  const request = {
    conversation_id: conversation.value.public_id,
    submit_action_id: submitActionId,
    value,
    expected_version: conversation.value.version,
    client_request_id: requestKey(fingerprint),
  }
  const result = await dispatchConversation(() => assistantApi.conversationClarification(request), '', {
    key: request.client_request_id,
    fingerprint,
    cardNotice: false,
    onNotSaved: () => undefined,
    onRejected: (error) => {
      // The server already folded the card (EXPIRED / SUBMITTED after refresh); only the card speaks.
      if (rejectionCode(error) === 'ACTION_EXPIRED') interactionNotices.value[submitActionId] = { kind: 'expired' }
      return ['ACTION_EXPIRED', 'ACTION_ALREADY_CONSUMED'].includes(rejectionCode(error))
    },
  })
  if (result.outcome === 'accepted') scrollToBottomForce(true)
}

const canStopLoop = computed(() => sendingText.value && activeLoopEntryId.value !== null)

const stopLoop = async (): Promise<void> => {
  const entryId = activeLoopEntryId.value
  if (entryId === null) return
  try {
    await assistantApi.stopConversationEntry(entryId, activeConversationId())
  } finally {
    loopAbortController?.abort()
    loopAbortController = null
    activeLoopEntryId.value = null
    liveLoopProcess.value = null
    sendingText.value = false
    routing.value = false
    await refreshConversation()
  }
}

const canStopGeneration = computed(() => (
  processingInFlight.value
  && task.value !== null
  && (activeTurnId.value ?? pendingRequest.value?.turnId ?? processingRecovery.value?.turnId ?? '') !== ''
))
// Module C: Dual-mode Stop Generation vs Cancel Task
const stopGeneration = async (): Promise<void> => {
  if (stoppingTurn.value || disposed) return
  const currentTask = task.value
  const turnId = activeTurnId.value ?? pendingRequest.value?.turnId ?? processingRecovery.value?.turnId ?? null
  if (currentTask === null || turnId === null || turnId === '') return
  stoppingTurn.value = true
  stopWriteInProgressNotice.value = ''
  const partialText = streamingText.value
  const pendingDisplay = pendingRequest.value?.displayText ?? ''
  const originalText = pendingDisplay !== '' ? pendingDisplay : lastSubmittedText.value
  userStoppedStream = true
  streamAbortController?.abort()
  streamAbortController = null
  try {
    const res = await assistantApi.stopTurn(currentTask.public_id, turnId)
    if (disposed) return
    if (res.reason === 'WRITE_IN_PROGRESS') {
      userStoppedStream = false
      stopWriteInProgressNotice.value = '正在写入 CRM，请稍候完成。'
      publishTask(res.task)
      if (res.task.processing_turn_id != null) {
        adoptProcessingTurn(res.task)
        if (processingRecovery.value !== null) {
          void startAutoRecovery(processingRecovery.value, '已受理，正在确认处理结果')
        }
      }
      return
    }
    stopAutoRecovery()
    processingRecovery.value = null
    resultPending.value = false
    pendingRequest.value = null
    endProcessing()
    streamingText.value = ''
    publishTask(res.task, undefined, false)
    stoppedGeneration.value = { text: originalText, partialText }
    await refreshConversation()
  } catch {
    if (!disposed) await refreshConversation()
  } finally {
    if (!disposed) stoppingTurn.value = false
  }
}

const cancelTaskDuringStream = async (): Promise<void> => {
  if (stoppingTurn.value || disposed) return
  await stopGeneration()
  if (disposed || stopWriteInProgressNotice.value !== '') return
  stoppedGeneration.value = null
  await cancelTask()
}

const regenerateStopped = (): void => {
  const stopped = stoppedGeneration.value
  if (stopped === null || stopped.text.trim() === '' || busy.value) return
  inputText.value = stopped.text
  stoppedGeneration.value = null
  void submitText()
}

// Module D: Composer Enhancements (D1 Local Draft, D2 @record, D3 Multimodal Entry)
/** One record picked with `@`; at most one per kind, and a manual pick outranks the page-carried record. */
interface ComposerRecordPick {
  kind: ConversationRecordKind
  id: string
  name: string
}
/** Drafts saved before CRM-294 stored a single customer pick. */
interface MentionedCustomer {
  public_id: string
  account_name: string
}
type SlashAction = AssistantCapabilities['actions'][number]
/** A `/` pick as saved in a draft: only valid against the same capability list it was picked from. */
interface StoredSlashAction {
  kind: string
  fingerprint: string
}
interface StoredAssistantDraft {
  text: string
  records?: ComposerRecordPick[] | undefined
  mentionedCustomer?: MentionedCustomer | null | undefined
  explicitAction?: StoredSlashAction | null
  updatedAt: string
}
// Server-issued per role and team, so a new entity reaches `/` without a client release.
const capabilities = shallowRef<AssistantCapabilities | null>(null)
const capabilitiesLoading = ref(false)
/** Every `@` pick in the composer; a manual pick replaces the page-carried record of the same kind. */
const mentionedRecords = shallowRef<ComposerRecordPick[]>([])
const selectedAction = shallowRef<SlashAction | null>(null)
// A restored pick waits for the list; a changed list drops it and keeps the text.
let restoredAction: StoredSlashAction | null = null
const draftRestoredAt = ref<string | null>(null)
let draftSaveTimer: ReturnType<typeof setTimeout> | null = null
let restoringDraft = false

const draftStorageKey = computed<string | null>(() => {
  const teamId = teamStore?.currentTeam?.id
  const userId = userStore?.userInfo?.id
  const convId = conversation.value?.public_id
  if (teamId === undefined || userId === undefined || convId === undefined || convId === '') return null
  return `crmwolf:assistant:draft:${teamId}:${userId}:${convId}`
})

/** Records a saved draft points at; drafts from before CRM-294 carry a single customer pick. */
const parseSavedRecords = (raw: unknown, legacyCustomer: unknown): ComposerRecordPick[] => {
  const picks: ComposerRecordPick[] = []
  if (Array.isArray(raw)) {
    for (const item of raw) {
      if (typeof item !== 'object' || item === null) continue
      const record = item as Record<string, unknown>
      const kind = record['kind']
      if (kind !== 'customer' && kind !== 'opportunity' && kind !== 'contract') continue
      if (typeof record['id'] === 'string' && typeof record['name'] === 'string') {
        picks.push({ kind, id: record['id'], name: record['name'] })
      }
    }
    return picks
  }
  if (typeof legacyCustomer === 'object' && legacyCustomer !== null) {
    const record = legacyCustomer as Record<string, unknown>
    if (typeof record['public_id'] === 'string' && typeof record['account_name'] === 'string') {
      picks.push({ kind: 'customer', id: record['public_id'], name: record['account_name'] })
    }
  }
  return picks
}
const formatDraftTime = (iso: string): string => {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const hours = String(date.getHours()).padStart(2, '0')
  const minutes = String(date.getMinutes()).padStart(2, '0')
  return `${hours}:${minutes}`
}

const clearStoredDraft = (keyOverride?: string | null): void => {
  if (draftSaveTimer !== null) {
    clearTimeout(draftSaveTimer)
    draftSaveTimer = null
  }
  draftRestoredAt.value = null
  restoredAction = null
  const key = keyOverride === undefined ? draftStorageKey.value : keyOverride
  if (key === null) return
  try {
    window.localStorage.removeItem(key)
  } catch {
    // Ignore storage quota/security errors.
  }
}

const applyRestoredAction = (): void => {
  const saved = restoredAction
  const list = capabilities.value
  if (saved === null || list === null) return
  restoredAction = null
  if (selectedAction.value !== null) return
  if (saved.fingerprint === list.fingerprint) {
    selectedAction.value = list.actions.find((item) => item.kind === saved.kind) ?? null
  }
  if (selectedAction.value === null && inputText.value.trim() === '' && mentionedRecords.value.length === 0) clearStoredDraft()
}

const clearDraft = (): void => {
  restoringDraft = true
  inputText.value = ''
  mentionedRecords.value = []
  selectedAction.value = null
  clearStoredDraft()
  restoringDraft = false
}

const scheduleDraftSave = (): void => {
  if (restoringDraft || disposed) return
  const key = draftStorageKey.value
  if (key === null) return
  if (draftSaveTimer !== null) clearTimeout(draftSaveTimer)
  draftSaveTimer = setTimeout(() => {
    draftSaveTimer = null
    if (disposed || draftStorageKey.value !== key) return
    const text = inputText.value
    const records = mentionedRecords.value
    const action = selectedAction.value
    const list = capabilities.value
    const explicitAction = action !== null && list !== null ? { kind: action.kind, fingerprint: list.fingerprint } : restoredAction
    try {
      if (text.trim() === '' && records.length === 0 && explicitAction === null) {
        window.localStorage.removeItem(key)
      } else {
        const payload: StoredAssistantDraft = {
          text,
          records,
          explicitAction,
          updatedAt: new Date().toISOString(),
        }
        window.localStorage.setItem(key, JSON.stringify(payload))
      }
    } catch {
      // Ignore storage quota/security errors.
    }
  }, 300)
}

watch([inputText, mentionedRecords, selectedAction], () => {
  scheduleDraftSave()
})

watch(draftStorageKey, (nextKey, prevKey) => {
  if (prevKey !== undefined && prevKey !== null && prevKey !== nextKey) {
    if (draftSaveTimer !== null) {
      clearTimeout(draftSaveTimer)
      draftSaveTimer = null
    }
    restoringDraft = true
    inputText.value = ''
    mentionedRecords.value = []
    selectedAction.value = null
    draftRestoredAt.value = null
    restoredAction = null
    restoringDraft = false
  }
  if (nextKey === null || inputText.value !== '' || mentionedRecords.value.length > 0 || selectedAction.value !== null) return
  try {
    const raw = window.localStorage.getItem(nextKey)
    if (raw === null) return
    const parsed: unknown = JSON.parse(raw)
    if (typeof parsed !== 'object' || parsed === null) return
    const record = parsed as Record<string, unknown>
    const savedText = typeof record['text'] === 'string' ? record['text'] : ''
    const savedRecords = parseSavedRecords(record['records'], record['mentionedCustomer'])
    const savedActionRaw = record['explicitAction']
    let savedAction: StoredSlashAction | null = null
    if (typeof savedActionRaw === 'object' && savedActionRaw !== null) {
      const actionRecord = savedActionRaw as Record<string, unknown>
      if (typeof actionRecord['kind'] === 'string' && typeof actionRecord['fingerprint'] === 'string') {
        savedAction = { kind: actionRecord['kind'], fingerprint: actionRecord['fingerprint'] }
      }
    }
    const updatedAt = typeof record['updatedAt'] === 'string' ? record['updatedAt'] : ''
    if (savedText.trim() === '' && savedRecords.length === 0 && savedAction === null) return
    restoringDraft = true
    inputText.value = savedText
    mentionedRecords.value = savedRecords
    restoredAction = savedAction
    draftRestoredAt.value = formatDraftTime(updatedAt) || '刚刚'
    restoringDraft = false
    applyRestoredAction()
  } catch {
    // Ignore malformed localStorage entries.
  }
}, { immediate: true })

let capabilitiesRequest = 0
const loadCapabilities = async (): Promise<void> => {
  const order = ++capabilitiesRequest
  capabilitiesLoading.value = true
  try {
    const next = await assistantApi.capabilities()
    if (disposed || order !== capabilitiesRequest) return
    capabilities.value = next
    const action = selectedAction.value
    if (action !== null) selectedAction.value = next.actions.find((item) => item.kind === action.kind) ?? null
    applyRestoredAction()
  } catch {
    // `/` offers nothing until the list loads; reopening the menu retries.
  } finally {
    if (order === capabilitiesRequest) capabilitiesLoading.value = false
  }
}
watch(() => teamStore?.currentTeam?.id, (teamId, prevTeamId) => {
  if (prevTeamId !== undefined && teamId !== prevTeamId) {
    capabilitiesRequest++
    capabilitiesLoading.value = false
    capabilities.value = null
    selectedAction.value = null
  }
  if (teamId !== undefined) void loadCapabilities()
}, { immediate: true })

onUnmounted(() => {
  if (draftSaveTimer !== null) {
    clearTimeout(draftSaveTimer)
    draftSaveTimer = null
  }
})

// D2: @record quick mention. Customers are always searchable; opportunities and contracts only with the matching view scope.
interface MentionItem {
  kind: ConversationRecordKind
  id: string
  name: string
}
interface MentionGroup {
  kind: ConversationRecordKind
  label: string
  items: MentionItem[]
}
const RECORD_KIND_LABELS: Record<ConversationRecordKind, string> = { customer: '客户', opportunity: '商机', contract: '合同' }
const mentionOpen = ref(false)
const mentionQuery = ref('')
const mentionGroups = shallowRef<MentionGroup[]>([])
const mentionResults = computed<readonly MentionItem[]>(() => mentionGroups.value.flatMap((group) => group.items))
const mentionLoading = ref(false)
const mentionActiveIndex = ref(0)
const mentionTriggerStart = ref<number | null>(null)
let mentionDebounceTimer: ReturnType<typeof setTimeout> | null = null
let mentionRequestSeq = 0
const canMentionOpportunities = computed(() => permissionStore?.hasAnyPermission(['opportunity:view:all', 'opportunity:view:own']) ?? false)
const canMentionContracts = computed(() => permissionStore?.hasAnyPermission(['contract:view:all', 'contract:view:own']) ?? false)
/** A list the server could not read shows nothing for that group; the other groups still answer the `@`. */
const settledItems = <T>(result: PromiseSettledResult<T[] | { items: T[] }>): T[] => {
  if (result.status === 'rejected') return []
  return Array.isArray(result.value) ? result.value : result.value.items
}

const closeMentionPopover = (): void => {
  mentionOpen.value = false
  mentionTriggerStart.value = null
  mentionQuery.value = ''
  mentionActiveIndex.value = 0
  // 丢弃在途请求与旧结果：下次打开从加载态开始，不闪上次的列表
  mentionRequestSeq += 1
  mentionGroups.value = []
  mentionLoading.value = false
  if (mentionDebounceTimer !== null) {
    clearTimeout(mentionDebounceTimer)
    mentionDebounceTimer = null
  }
}

const fetchMentionRecords = async (search: string): Promise<void> => {
  const reqId = ++mentionRequestSeq
  mentionLoading.value = true
  try {
    const trimmed = search.trim()
    const params = trimmed !== '' ? { search: trimmed } : {}
    // 有一类记录读不到（比如合同接口超时）不丢掉其它已匹配的记录。
    const [customers, opportunities, contracts] = await Promise.allSettled([
      customerApi.getCustomers({ ...params, limit: 6 }),
      canMentionOpportunities.value ? opportunityApi.getOpportunities({ ...params, limit: 4 }) : Promise.resolve([]),
      canMentionContracts.value ? contractApi.getContracts({ ...params, limit: 4 }) : Promise.resolve([])
    ])
    if (disposed || reqId !== mentionRequestSeq) return
    mentionGroups.value = [
      {
        kind: 'customer' as const, label: RECORD_KIND_LABELS.customer,
        items: settledItems<CustomerResponse>(customers).map((item) => ({ kind: 'customer' as const, id: item.public_id, name: item.account_name }))
      },
      {
        kind: 'opportunity' as const, label: RECORD_KIND_LABELS.opportunity,
        items: settledItems<OpportunityListResponse>(opportunities).map((item) => ({ kind: 'opportunity' as const, id: item.public_id, name: item.opportunity_name }))
      },
      {
        kind: 'contract' as const, label: RECORD_KIND_LABELS.contract,
        items: settledItems<ContractListResponse>(contracts).map((item) => ({ kind: 'contract' as const, id: String(item.id), name: item.contract_name }))
      }
    ].filter((group) => group.items.length > 0)
    mentionActiveIndex.value = 0
  } finally {
    if (!disposed && reqId === mentionRequestSeq) mentionLoading.value = false
  }
}

const scheduleMentionSearch = (search: string): void => {
  if (mentionDebounceTimer !== null) clearTimeout(mentionDebounceTimer)
  // 防抖期间即处于加载态，并作废在途请求，避免先闪「未找到」
  mentionRequestSeq += 1
  mentionLoading.value = true
  mentionDebounceTimer = setTimeout(() => {
    mentionDebounceTimer = null
    void fetchMentionRecords(search)
  }, 200)
}

const openMentionPopover = (): void => {
  if (inputDisabled.value) return
  closeSlashPopover()
  mentionTriggerStart.value = null
  mentionQuery.value = ''
  mentionOpen.value = true
  void fetchMentionRecords('')
  void nextTick(() => { getComposerEl()?.focus({ preventScroll: true }) })
}

const detectMentionTrigger = (): void => {
  if (inputDisabled.value) {
    if (mentionOpen.value) closeMentionPopover()
    return
  }
  const el = getComposerEl()
  const caretPos = el?.selectionStart ?? inputText.value.length
  const beforeCaret = inputText.value.slice(0, caretPos)
  const match = /(?:^|\s)@([^\s@]*)$/.exec(beforeCaret)
  if (match !== null) {
    const query = match[1] ?? ''
    mentionTriggerStart.value = caretPos - query.length - 1
    mentionQuery.value = query
    mentionOpen.value = true
    scheduleMentionSearch(query)
  } else if (mentionTriggerStart.value !== null) {
    closeMentionPopover()
  }
}

watch(inputText, () => {
  detectMentionTrigger()
  detectSlashTrigger()
})

const selectMentionRecord = (item: MentionItem): void => {
  // One pick per kind: picking a customer again replaces the earlier customer.
  mentionedRecords.value = [...mentionedRecords.value.filter((record) => record.kind !== item.kind), item]
  const start = mentionTriggerStart.value
  if (start !== null) {
    const el = getComposerEl()
    const caretPos = el?.selectionStart ?? inputText.value.length
    const end = Math.max(start + 1, caretPos)
    const before = inputText.value.slice(0, start)
    const after = inputText.value.slice(end)
    inputText.value = `${before}${after}`.replace(/^\s+/, '')
  }
  closeMentionPopover()
  void nextTick(() => { getComposerEl()?.focus({ preventScroll: true }) })
}

const removeMentionedRecord = (kind: ConversationRecordKind): void => {
  mentionedRecords.value = mentionedRecords.value.filter((record) => record.kind !== kind)
}


// / explicit action picker
const slashOpen = ref(false)
const slashQuery = ref('')
const slashActiveIndex = ref(0)
const slashTriggerStart = ref<number | null>(null)

const filteredSlashActions = computed<readonly SlashAction[]>(() => {
  const actions = capabilities.value?.actions ?? []
  const q = slashQuery.value.trim().toLowerCase()
  if (q === '') return actions
  return actions.filter((item) => (
    item.label.toLowerCase().includes(q)
    || item.description.toLowerCase().includes(q)
    || item.kind.toLowerCase().includes(q)
    || item.keywords.some((kw) => kw.toLowerCase().includes(q))
  ))
})

const slashEmptyText = computed(() => {
  if (capabilities.value === null) return '快捷操作暂时无法加载，请重新打开菜单重试'
  return capabilities.value.actions.length === 0 ? '当前角色暂无可用的快捷操作' : '未找到匹配的操作'
})
watch(slashOpen, (open) => {
  if (open && capabilities.value === null && !capabilitiesLoading.value) void loadCapabilities()
})

const closeSlashPopover = (): void => {
  slashOpen.value = false
  slashTriggerStart.value = null
  slashQuery.value = ''
  slashActiveIndex.value = 0
}

const handleComposerPopoverOpenChange = (open: boolean): void => {
  if (!open) {
    closeMentionPopover()
    closeSlashPopover()
  }
}

// 浮层锚定在整个输入区：输入区内的点击/聚焦（含打开后把光标交回输入框）不算「外部」，不关闭浮层
const handleComposerPopoverInteractOutside = (event: CustomEvent<{ originalEvent: Event }>): void => {
  const target = event.detail.originalEvent.target
  if (target instanceof Element && target.closest('[data-assistant-composer]') !== null) event.preventDefault()
}

const openSlashPopover = (): void => {
  if (inputDisabled.value) return
  closeMentionPopover()
  slashTriggerStart.value = null
  slashQuery.value = ''
  slashActiveIndex.value = 0
  slashOpen.value = true
  void nextTick(() => { getComposerEl()?.focus({ preventScroll: true }) })
}

const detectSlashTrigger = (): void => {
  if (inputDisabled.value) {
    if (slashOpen.value) closeSlashPopover()
    return
  }
  const el = getComposerEl()
  const caretPos = el?.selectionStart ?? inputText.value.length
  const beforeCaret = inputText.value.slice(0, caretPos)
  const match = /(?:^|\s)\/([^\s/]*)$/.exec(beforeCaret)
  if (match !== null) {
    if (mentionOpen.value) closeMentionPopover()
    const query = match[1] ?? ''
    slashTriggerStart.value = caretPos - query.length - 1
    slashQuery.value = query
    slashActiveIndex.value = 0
    slashOpen.value = true
  } else if (slashTriggerStart.value !== null) {
    closeSlashPopover()
  }
}

/** Take the 「/…」 trigger out of the composer: it named the command, it is not part of what the rep typed. */
const consumeSlashTrigger = (): void => {
  const start = slashTriggerStart.value
  if (start === null) return
  const el = getComposerEl()
  const caretPos = el?.selectionStart ?? inputText.value.length
  const end = Math.max(start + 1, caretPos)
  const before = inputText.value.slice(0, start)
  const after = inputText.value.slice(end)
  inputText.value = `${before}${after}`.replace(/^\s+/, '')
}

const selectSlashAction = (action: SlashAction): void => {
  selectedAction.value = action
  consumeSlashTrigger()
  closeSlashPopover()
  void nextTick(() => { getComposerEl()?.focus({ preventScroll: true }) })
}

const removeSelectedAction = (): void => {
  selectedAction.value = null
}

onUnmounted(() => {
  if (mentionDebounceTimer !== null) {
    clearTimeout(mentionDebounceTimer)
    mentionDebounceTimer = null
  }
})

// D3: Multimodal entry (clipboard paste + file picker + validation)
const ALLOWED_IMAGE_MIME_TYPES: ReadonlySet<ConversationAttachmentRef['mime_type']> = new Set([
  'image/png',
  'image/jpeg',
  'image/webp',
])
const MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
const MAX_ATTACHMENTS = 3
interface PendingAttachment {
  id: string
  file: File
  file_name: string
  mime_type: ConversationAttachmentRef['mime_type']
  size_bytes: number
  /** Server ref once stored; a retried send reuses it instead of uploading again. */
  uploaded: ConversationAttachmentRef | null
}
const pendingAttachments = shallowRef<PendingAttachment[]>([])
const attachmentError = ref('')
const fileInputRef = ref<HTMLInputElement | null>(null)
const attachmentPreviewUrls = ref<Record<string, string>>({})
const attachmentPreviewFailed = ref<Record<string, boolean>>({})
const loadingAttachmentUrls = new Set<string>()
const createdAttachmentObjectUrls = new Set<string>()

const registerAttachmentPreviewUrl = (fileUrl: string, objectUrl: string): void => {
  createdAttachmentObjectUrls.add(objectUrl)
  attachmentPreviewUrls.value = { ...attachmentPreviewUrls.value, [fileUrl]: objectUrl }
}

/** Server expiry wins over fetch state; while a preview is still loading the chip shows only the name. */
const attachmentStatusText = (att: ConversationMessageAttachment): string => {
  if (att.expired) return '图片已过期（保留 90 天）'
  return attachmentPreviewFailed.value[att.file_url] === true ? '图片加载失败' : ''
}

const ensureAttachmentPreviews = (items: ChatEntry[]): void => {
  if (typeof assistantApi.fetchAttachmentBlobUrl !== 'function') return
  for (const entry of items) {
    if (entry.role !== 'user' || entry.attachments === undefined) continue
    for (const att of entry.attachments) {
      const url = att.file_url
      if (
        att.expired
        || attachmentPreviewUrls.value[url] !== undefined
        || attachmentPreviewFailed.value[url] === true
        || loadingAttachmentUrls.has(url)
      ) {
        continue
      }
      loadingAttachmentUrls.add(url)
      void assistantApi.fetchAttachmentBlobUrl(url).then((objectUrl) => {
        if (disposed) {
          window.URL.revokeObjectURL(objectUrl)
          return
        }
        registerAttachmentPreviewUrl(url, objectUrl)
      }).catch(() => {
        if (!disposed) {
          attachmentPreviewFailed.value = { ...attachmentPreviewFailed.value, [url]: true }
        }
      }).finally(() => {
        loadingAttachmentUrls.delete(url)
      })
    }
  }
}
onUnmounted(() => {
  if (typeof window.URL.revokeObjectURL === 'function') {
    for (const objectUrl of createdAttachmentObjectUrls) {
      window.URL.revokeObjectURL(objectUrl)
    }
  }
  createdAttachmentObjectUrls.clear()
})

const isAllowedImageMime = (mime: string): mime is ConversationAttachmentRef['mime_type'] => (
  ALLOWED_IMAGE_MIME_TYPES.has(mime as ConversationAttachmentRef['mime_type'])
)

const uploadPendingAttachments = async (): Promise<ConversationAttachmentRef[]> => {
  const stored = await Promise.all(pendingAttachments.value.map(async (item) => ({
    ...item,
    uploaded: item.uploaded ?? await assistantApi.uploadAttachment(item.file),
  })))
  pendingAttachments.value = stored
  return stored.map((item) => item.uploaded)
}

// Attachments are frozen while a send uploads them, so the sent set is exactly the visible chips.
const addAttachmentFiles = (files: FileList | File[]): void => {
  if (sendingText.value) return
  attachmentError.value = ''
  const incoming = Array.from(files)
  if (incoming.length === 0) return
  const next = [...pendingAttachments.value]
  for (const file of incoming) {
    if (next.length >= MAX_ATTACHMENTS) {
      attachmentError.value = '最多支持添加 3 张图片附件。'
      break
    }
    if (!isAllowedImageMime(file.type)) {
      attachmentError.value = '仅支持 PNG、JPEG、WEBP 格式图片。'
      continue
    }
    if (file.size <= 0 || file.size > MAX_ATTACHMENT_BYTES) {
      attachmentError.value = '单张图片大小不能超过 10MB。'
      continue
    }
    next.push({
      id: crypto.randomUUID(),
      file,
      file_name: file.name || `screenshot-${next.length + 1}.png`,
      mime_type: file.type,
      size_bytes: file.size,
      uploaded: null,
    })
  }
  pendingAttachments.value = next
}

const onComposerPaste = (event: ClipboardEvent): void => {
  if (inputDisabled.value) return
  const files: File[] = []
  const items = event.clipboardData?.items
  if (items !== undefined) {
    for (const item of Array.from(items)) {
      if (item.kind === 'file' && item.type.startsWith('image/')) {
        const file = item.getAsFile()
        if (file !== null) files.push(file)
      }
    }
  }
  if (files.length === 0 && event.clipboardData?.files !== undefined) {
    for (const file of Array.from(event.clipboardData.files)) {
      if (file.type.startsWith('image/')) files.push(file)
    }
  }
  if (files.length > 0) {
    event.preventDefault()
    addAttachmentFiles(files)
  }
}

const openFilePicker = (): void => {
  if (inputDisabled.value) return
  fileInputRef.value?.click()
}

const onFileInputChange = (event: Event): void => {
  const input = event.target as HTMLInputElement | null
  if (input?.files != null && input.files.length > 0) {
    const prevCount = pendingAttachments.value.length
    addAttachmentFiles(input.files)
    if (isMobileViewport.value && (pendingAttachments.value.length > prevCount || attachmentError.value !== '')) {
      expandMobileComposer(false)
    }
  }
  if (input !== null) input.value = ''
}

const removeAttachment = (id: string): void => {
  if (sendingText.value) return
  pendingAttachments.value = pendingAttachments.value.filter((item) => item.id !== id)
  attachmentError.value = ''
}

const formatFileSize = (bytes: number): string => {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

const openPendingDraft = async (draft: PendingEntityDraft): Promise<void> => {
  const view = conversation.value
  if (busy.value || view === null) return
  // A draft parked in another conversation opens there; this one keeps its place.
  if (draft.conversation_public_id != null && draft.conversation_public_id !== view.public_id) {
    emit('switch-conversation', { kind: 'id', conversationId: draft.conversation_public_id, taskPublicId: draft.public_id })
    return
  }
  await dispatchConversation(() => assistantApi.focusConversation(draft.public_id, view.version, view.public_id), draft.label)
}

// The server already holds this request (its original key); continuing cannot save it twice.
const showContinuePending = computed(() => !reconciliationRequired.value && resultPending.value && !autoRecovering.value
  && !autoResumingPending.value && pendingResumeFailed.value
  && processingRecovery.value === null && lostSend.value === null && canResumeConversation.value)
const lostSendNotice = computed(() => {
  const lost = lostSend.value
  if (lost?.phase === 'unconfirmed') return UNCONFIRMED_MESSAGE
  return lost?.phase === 'not_saved' && !lost.cardNotice ? NOT_SAVED_MESSAGE : ''
})
const showReprocess = computed(() => !reconciliationRequired.value && reprocessAllowed.value && reprocessTarget.value !== null && !autoRecovering.value)

const runSingleReconcile = async (targetId: string, token: number, navigation: number): Promise<'settled' | 'unknown'> => {
  if (reconcileInFlight) return 'unknown'
  reconcileInFlight = true
  try {
    const reconciled = await assistantApi.reconcileTask(targetId)
    if (disposed || navigation !== navigationVersion || token !== reconcileToken) return 'settled'
    if (task.value?.public_id === reconciled.task.public_id && reconciled.task.version >= task.value.version) {
      task.value = reconciled.task
    }
    if (reconciled.outcome === 'WRITTEN' || reconciled.outcome === 'NOT_WRITTEN'
      || (reconciled.outcome === 'NOOP' && reconciled.task.reconciliation_required !== true)) {
      clearUnknownResult(reconciled.task.public_id)
      reprocessAllowed.value = false
      reprocessTarget.value = null
      recoveryNotice.value = ''
      stopAutoReconcile(true)
      if (reconciled.outcome === 'NOT_WRITTEN') {
        resetProcessingEpisode()
        reconcileNotWrittenNotice.value = RECONCILE_NOT_WRITTEN_NOTICE
      }
      await refreshConversation()
      if (disposed || navigation !== navigationVersion) return 'settled'
      if (reconciled.outcome === 'WRITTEN' && reconciled.followup_turn_id !== null
        && processingRecovery.value === null && task.value?.public_id === reconciled.task.public_id
        && task.value.status === 'ACTIVE' && task.value.processing_turn_id === reconciled.followup_turn_id) {
        processingRecovery.value = { targetId: reconciled.task.public_id, turnId: reconciled.followup_turn_id, cursor: 0 }
      }
      const successor = processingRecovery.value
      if (navigation === navigationVersion && successor !== null) await recoverProcessingTurn()
      return 'settled'
    }
    reconcileUnknownResult(reconciled.task)
    return 'unknown'
  } catch {
    return 'unknown'
  } finally {
    reconcileInFlight = false
  }
}

const scheduleReconcileAttempt = (taskId: string, token: number, navigation: number, index: number): void => {
  const delay = RECONCILE_DELAYS_MS[index]
  if (delay === undefined) {
    if (!disposed && navigation === navigationVersion && token === reconcileToken && reconciliationRequired.value) {
      reconcilePhase.value = 'unconfirmed'
    }
    return
  }
  reconcileTimer = setTimeout(() => {
    reconcileTimer = null
    if (disposed || navigation !== navigationVersion || token !== reconcileToken || !reconciliationRequired.value) return
    void (async (): Promise<void> => {
      const result = await runSingleReconcile(taskId, token, navigation)
      if (result === 'settled') return
      if (disposed || navigation !== navigationVersion || token !== reconcileToken || !reconciliationRequired.value) return
      scheduleReconcileAttempt(taskId, token, navigation, index + 1)
    })()
  }, delay)
}

const startAutoReconcile = (targetId?: string): void => {
  const taskId = targetId ?? task.value?.public_id
  if (disposed || taskId === undefined || !reconciliationRequired.value) return
  reconcileToken += 1
  const token = reconcileToken
  const navigation = navigationVersion
  stopAutoReconcile(false)
  reconcilePhase.value = 'checking'
  reconcileNotWrittenNotice.value = ''
  recoveryNotice.value = ''
  scheduleReconcileAttempt(taskId, token, navigation, 0)
}

const manualReconcileCheck = async (): Promise<void> => {
  const currentTask = task.value
  if (disposed || currentTask === null || !reconciliationRequired.value || reconcileInFlight || submitting.value) return
  reconcileToken += 1
  const token = reconcileToken
  const navigation = navigationVersion
  stopAutoReconcile(false)
  reconcilePhase.value = 'checking'
  const result = await runSingleReconcile(currentTask.public_id, token, navigation)
  if (result === 'unknown' && !disposed && navigation === navigationVersion && token === reconcileToken && reconciliationRequired.value) {
    reconcilePhase.value = 'unconfirmed'
  }
}

watch([reconciliationRequired, (): string | undefined => task.value?.public_id] as const, ([required, taskId]) => {
  if (required && taskId !== undefined) {
    stopAutoRecovery()
    startAutoReconcile(taskId)
  } else {
    reconcileToken += 1
    stopAutoReconcile(true)
  }
})

const reprocessTurn = async (): Promise<void> => {
  const pending = reprocessTarget.value
  if (reconciliationRequired.value || pending === null || !reprocessAllowed.value || submitting.value) return
  const navigation = navigationVersion
  submitting.value = true
  recoveryToken += 1
  const token = recoveryToken
  stopAutoRecovery()
  try {
    const previouslyFocused = task.value
    const current = await assistantApi.getTurn(pending.targetId, pending.turnId, pending.cursor)
    if (disposed || navigation !== navigationVersion || token !== recoveryToken || task.value?.public_id !== pending.targetId
      || current.turn_id !== pending.turnId || current.task.public_id !== pending.targetId) return
    const focused = task.value
    if (focused === null || current.task.version < focused.version) return
    const priorCursor = Math.max(pending.cursor, ...current.events.map((event) => event.seq))
    if (focused !== previouslyFocused && current.task.version === focused.version) return
    const currentAuthority = focused.status === 'ACTIVE' && focused.reprocess_turn_id === pending.turnId
    const reportedUnknown = current.events.some((event) => event.event === 'error' && event.data['code'] === 'UNKNOWN_COMMIT_RESULT')
    const reply = applyTurnEvents(pending.turnId, current.events, current.task)
    publishTask(current.task, reply, current.status === 'SUCCEEDED' && !current.events.some((event) => event.event === 'error'))
    if (reportedUnknown || reconciliationRequired.value || current.reprocess_allowed !== true || current.task.reprocess_turn_id !== pending.turnId) {
      reprocessAllowed.value = false
      reprocessTarget.value = null
      return
    }
    if (!currentAuthority || disposed || navigation !== navigationVersion || token !== recoveryToken || reconciliationRequired.value
      || task.value?.public_id !== pending.targetId || task.value.reprocess_turn_id !== pending.turnId) return
    const preRetryTask = task.value
    const restarted = await assistantApi.retryTurn(pending.targetId, pending.turnId, current.lease_version, priorCursor)
    if (disposed || navigation !== navigationVersion || token !== recoveryToken || task.value?.public_id !== pending.targetId
      || restarted.turn_id !== pending.turnId || restarted.task.public_id !== pending.targetId) return
    const restartedFocus = task.value
    if (restartedFocus === null || restarted.task.version < restartedFocus.version
      || (restartedFocus !== preRetryTask && restarted.task.version === restartedFocus.version)) return
    resetProcessingEpisode()
    beginProcessing()
    const retry = { ...pending, cursor: Math.max(priorCursor, ...restarted.events.map((event) => event.seq)) }
    applyTurnEvents(pending.turnId, restarted.events.filter((event) => event.seq > priorCursor), restarted.task)
    publishTask(restarted.task, undefined, restarted.status === 'SUCCEEDED' && !restarted.events.some((event) => event.event === 'error'))
    if (restarted.status === 'PENDING' || restarted.status === 'RUNNING') {
      await startAutoRecovery(retry, '已受理，正在确认处理结果')
    }
  } catch {
    if (disposed || navigation !== navigationVersion) return
    await refreshConversation()
  } finally {
    if (!disposed && navigation === navigationVersion) submitting.value = false
  }
}

const tryAutoResumePending = async (forceOnOnline = false): Promise<void> => {
  if (disposed || autoResumingPending.value || submitting.value || reconciliationRequired.value
    || processingRecovery.value !== null || lostSend.value !== null || !canResumeConversation.value) return
  const version = conversation.value?.version ?? null
  if (!forceOnOnline && version !== null && autoResumeAttemptedVersion === version) return
  autoResumeAttemptedVersion = version
  autoResumingPending.value = true
  pendingResumeFailed.value = false
  try {
    await dispatchConversation(() => assistantApi.resumeConversation(activeConversationId()), '')
    if (!disposed && canResumeConversation.value && processingRecovery.value === null && !reconciliationRequired.value) {
      pendingResumeFailed.value = true
    }
  } finally {
    if (!disposed) autoResumingPending.value = false
  }
}

const retryPending = async (): Promise<void> => {
  if (reconciliationRequired.value) {
    await manualReconcileCheck()
    return
  }
  if (submitting.value || !showContinuePending.value) return
  pendingResumeFailed.value = false
  await dispatchConversation(() => assistantApi.resumeConversation(activeConversationId()), '')
  if (!disposed && canResumeConversation.value && processingRecovery.value === null && !reconciliationRequired.value) {
    pendingResumeFailed.value = true
  }
}

const explicitNone = ref(false)
const gapNone = (entry: ChatEntry): Promise<void> => {
  if (submitting.value || resultPending.value || !showExplicitNone(entry)) return Promise.resolve()
  explicitNone.value = true
  return Promise.resolve()
}

const busy = computed(() => submitting.value || resultPending.value || reconciliationRequired.value || lostSendBlocking.value)

const visibleEntries = computed(() => entries.value.filter((entry) => entry.projection?.visibility !== 'COVERED'))
const isSeparator = (entry: ChatEntry): boolean => entry.role === 'assistant' && entry.outcome === 'task_completed'
// 同一轮里连续的助手条目只在首条出头像；任务完成分隔线之后再出现的助手消息重新出头像。
const showsAvatar = (index: number): boolean => {
  const entry = visibleEntries.value[index]
  if (entry === undefined || entry.role !== 'assistant' || isSeparator(entry)) return false
  const previous = visibleEntries.value[index - 1]
  return previous === undefined || previous.role !== 'assistant' || isSeparator(previous)
}
// 轮次之间 24（$space-6）；同一轮里连续的助手条目之间 16（$space-4）。
const entrySpacing = (index: number): string => {
  const entry = visibleEntries.value[index]
  const previous = visibleEntries.value[index - 1]
  if (index === 0 || entry === undefined || previous === undefined) return ''
  return entry.role === 'assistant' && !isSeparator(entry) && previous.role === 'assistant' && !isSeparator(previous)
    ? 'mt-space-4'
    : 'mt-space-6'
}
// 等待确认不锁输入（CRM-294）：只有加载中、处理中、结果待核对、发送结果未知时才禁用；原因用一行文字说明，不靠边框变色。
const inputDisabled = computed(() => loadingConversation.value || conversation.value === null || busy.value)
const hasAnswered = computed(() => visibleEntries.value.some((entry) => entry.role === 'assistant' && !isSeparator(entry)))
const waitingHint = computed(() => (busy.value ? null : conversation.value?.waiting_hint ?? null))
// 快捷提问（画面 28）：最多 3 个，跟着语境变——空闲、回答后、等待中各不相同；带圆点的会触发写入，点了同样先出确认卡。
interface QuickQuestion {
  key: string
  label: string
  write: boolean
  kind: 'send' | 'fill' | 'cancel'
  /** Text put into the composer for a `fill` chip. */
  fill?: string
}
const ACTIVITY_TIME_EDIT_WAITING_TYPES: readonly string[] = ['CONFIRMATION', 'CONFIRMATION_EDIT']
const idleQuestions = computed<QuickQuestion[]>(() => {
  // Fixed starters (idea §11); the carried customer's name replaces the sample one.
  const carried = pageContextRecord.value?.kind === 'customer' ? pageContextRecord.value.name : ''
  const customer = carried !== '' ? carried : SAMPLE_CUSTOMER
  return [
    { key: 'idle-progress', label: `${customer}最近三次跟进聊了什么`, write: false, kind: 'send' },
    { key: 'idle-metric', label: '本月回款率比上月降了多少', write: false, kind: 'send' },
    { key: 'idle-record', label: '记一条今天的沟通', write: true, kind: 'fill', fill: carried !== '' ? `今天和${carried}沟通了，` : '今天和客户沟通了，' }
  ]
})
const answerQuestions = computed<QuickQuestion[]>(() => {
  // Only the latest answer offers follow-ups, and only until the rep sends the next message.
  for (let index = visibleEntries.value.length - 1; index >= 0; index -= 1) {
    const entry = visibleEntries.value[index]
    if (entry === undefined || isSeparator(entry)) continue
    if (entry.role !== 'assistant' || entry.ui === null || entry.ui === undefined) return []
    const inlineLabels = new Set(
      entry.ui.blocks
        .flatMap((block) => (block.type === 'notice' ? (block.actions ?? []) : []))
        .filter((action): action is Extract<AgentUIAction, { type: 'ask_question' }> => action.type === 'ask_question')
        .map((action) => action.label.trim())
    )
    return entry.ui.suggested_actions
      .filter((action): action is Extract<AgentUIAction, { type: 'ask_question' }> => (
        action.type === 'ask_question' && !inlineLabels.has(action.label.trim())
      ))
      .slice(0, 3)
      .map((action) => ({ key: action.action_id, label: action.label, write: action.write === true, kind: 'send' as const }))
  }
  return []
})
const waitingQuestions = computed<QuickQuestion[]>(() => {
  if (waiting.value === null) return []
  if (ACTIVITY_TIME_EDIT_WAITING_TYPES.includes(waiting.value.type)) {
    return [{ key: 'wait-edit', label: '把时间改成', write: false, kind: 'fill' as const, fill: '把这条的时间改成' }]
  }
  return []
})
const quickQuestions = computed<QuickQuestion[]>(() => {
  // An empty conversation shows only the three start cards (idea Q2 = A); chips join once it has content.
  if (visibleEntries.value.length === 0) return []
  if (waiting.value !== null) return waitingQuestions.value
  if (hasAnswered.value) return answerQuestions.value
  return idleQuestions.value
})
const pickQuickQuestion = (question: QuickQuestion): void => {
  if (inputDisabled.value) return
  if (question.kind === 'cancel') {
    void cancelTask()
    return
  }
  if (question.kind === 'fill') {
    applyEmptySuggestion(question.fill ?? question.label)
    return
  }
  void askAssistantQuestion(question.label)
}
// Only recording an activity needs words; every create action opens its form empty.
const canSubmitWithAction = computed(() => selectedAction.value !== null && selectedAction.value.business_action !== 'record_activity')
const sendDisabled = computed(() => inputDisabled.value || (inputText.value.trim() === '' && pendingAttachments.value.length === 0 && !canSubmitWithAction.value))
const applyEmptySuggestion = (suggestion: string): void => {
  if (inputDisabled.value) return
  inputText.value = suggestion
  if (isMobileViewport.value) mobileComposerExpanded.value = true
  void nextTick(() => {
    syncComposerHeight()
    getComposerEl()?.focus({ preventScroll: true })
  })
}
const isMobileLockedPill = computed(() => reconciliationRequired.value)
const isMobileProcessingPill = computed(() => (
  !isMobileLockedPill.value && (
    sendingText.value
    || routing.value
    || processing.value.active
    || lostSendBlocking.value
    || autoResumingPending.value
    || showContinuePending.value
  )
))
// 执行过程卡在场时它就是唯一的进度锚点，pill 只留文字不再转圈。
const mobilePillSpinning = computed(() => (
  sendingText.value || routing.value || processing.value.active || lostSend.value?.phase === 'checking' || autoResumingPending.value
))
const hasComposerDraft = computed(() => (
  inputText.value.trim() !== ''
  || pendingAttachments.value.length > 0
  || selectedAction.value !== null
  || mentionedRecords.value.length > 0
))
// 移动端输入区四态：pill 空闲胶囊 / draft 有草稿胶囊 / sheet 展开大框 / locked 结果待核对或处理中的单行胶囊。
// locked 优先于 sheet；离开 locked 时回到胶囊，不会自动重新展开。桌面端为 null。
type MobileComposerState = 'pill' | 'draft' | 'sheet' | 'locked'
const mobileComposerState = computed((): MobileComposerState | null => {
  if (!isMobileViewport.value) return null
  if (isMobileLockedPill.value || isMobileProcessingPill.value) return 'locked'
  if (mobileComposerExpanded.value) return 'sheet'
  return hasComposerDraft.value ? 'draft' : 'pill'
})
const isMobileComposerExpanded = computed(() => mobileComposerState.value === 'sheet')
const showMobileCollapsedPill = computed(() => mobileComposerState.value !== null && mobileComposerState.value !== 'sheet')
// The carried record floats one band above the collapsed pill; the root then tells the message list and the
// transient stack to keep that band clear.
const showMobileContext = computed(() => showMobileCollapsedPill.value && contextRecordLabel.value !== '')
const MOBILE_PILL_PLACEHOLDER = '输入问题或跟进内容…'
const mobileDraftSummary = computed((): string => {
  const parts: string[] = []
  if (selectedAction.value !== null) parts.push(`/${selectedAction.value.label}`)
  for (const record of mentionedRecords.value) parts.push(`@${record.name}`)
  const trimmed = inputText.value.trim()
  if (trimmed !== '') parts.push(trimmed)
  if (parts.length === 0 && pendingAttachments.value.length > 0) {
    return `已选 ${pendingAttachments.value.length} 张图片`
  }
  return parts.join(' ')
})
const mobileLockedLabel = RECONCILE_LOCKED_HINT
const mobileProcessingLabel = computed((): string => {
  if (lostSend.value?.phase === 'checking') return '保存中…'
  if (lostSend.value?.phase === 'unconfirmed') return lostSendNotice.value || '正在确认是否已保存…'
  if (autoResumingPending.value && !processing.value.active && !recoveryNotice.value) return '正在恢复上一条请求…'
  if (showContinuePending.value) return PENDING_RESUME_FALLBACK_NOTICE
  if (routing.value) return '正在处理…'
  return recoveryNotice.value || processingHint.value || '正在处理…'
})
const expandMobileComposer = (focusInput = true): void => {
  if (!isMobileViewport.value || isMobileLockedPill.value || isMobileProcessingPill.value) return
  mobileComposerExpanded.value = true
  void nextTick(() => {
    syncComposerHeight()
    if (focusInput && !inputDisabled.value) {
      getComposerEl()?.focus({ preventScroll: true })
    }
  })
}
const collapseMobileComposer = (): void => {
  closeMentionPopover()
  closeSlashPopover()
  mobileComposerExpanded.value = false
  getComposerEl()?.blur()
}
watch(isMobileViewport, (mobile) => {
  if (!mobile) {
    mobileComposerExpanded.value = false
    mobileKeyboardOpen.value = false
    mobileKeyboardInset.value = 0
  }
})
watch([isMobileLockedPill, isMobileProcessingPill], ([locked, proc]) => {
  if ((locked || proc) && mobileComposerExpanded.value) {
    closeMentionPopover()
    closeSlashPopover()
    mobileComposerExpanded.value = false
  }
})
watch([isMobileComposerExpanded, isMobileViewport, mobileKeyboardOpen], ([expanded, mobile, kb]) => {
  setMobileNavHidden(mobile && (expanded || kb))
}, { immediate: true })
// 一轮处理或结果待核对把输入框锁住时如果焦点因此丢回页面，解锁后平滑交回输入框；等待期间用户去了别的控件
// （历史浮层、卡片按钮）就不抢焦点。首次加载不算锁，所以打开或切换会话不会自动聚焦。待办卡片不再锁输入（CRM-294）。
let inputLockObserved = false
watch(inputDisabled, (disabled, wasDisabled) => {
  if (disabled) {
    inputLockObserved = true
    return
  }
  if (!wasDisabled || !inputLockObserved || reconciliationRequired.value || isMobileViewport.value) return
  inputLockObserved = false
  void nextTick(() => {
    if (inputDisabled.value) return
    // A disabled control drops focus to the page (some browsers keep it on the control itself).
    const active = document.activeElement
    if (active !== document.body && active !== getComposerEl()) return
    getComposerEl()?.focus({ preventScroll: true })
  })
})
const loadFailurePolicy = computed(() => {
  const failure = loadFailure.value
  if (failure === null) return null
  const policy = CONVERSATION_LOAD_POLICIES[failure.kind]
  return historyError.value === policy.title ? policy : null
})
const loadFailureDescription = computed(() => (
  loadFailurePolicy.value?.showDetail === true ? loadFailure.value?.detail ?? '' : ''
))
// Without a conversation there is nothing to keep on screen, so the failure owns the page instead of a banner.
const firstScreenLoadFailed = computed(() => conversation.value === null && historyError.value !== '')
const historyErrorFeedback = computed<FeedbackError | null>(() => (
  historyError.value === '' || conversation.value === null
    ? null
    : { title: historyError.value, description: loadFailureDescription.value }
))
// 聊天里的实时阶段走同一个执行过程块：阶段映射成步骤，耗时与评分作为右侧元信息。
const liveProcess = computed<ProcessBlock | null>(() => {
  const stages = processing.value.stages
  if (stages.length === 0) return null
  return {
    id: 'live-process',
    type: 'process',
    title: '执行过程',
    items: stages.map((stage) => ({ key: stage.name, title: STAGE_LABELS[stage.name](stage.subject), status: LIVE_STAGE_STATUS[stage.status] })),
  }
})
const liveStageMeta = (stage: LiveStage): ProcessItemMeta => {
  const segment = stage.segment
  if (stage.status === 'done') {
    return { text: [
      segment === undefined ? '' : `已完成 ${segment.total}/${segment.total} 段`,
      stage.ms === undefined ? '' : formatDuration(stage.ms),
      stage.score === undefined ? '' : `${stage.score} 分`
    ].filter((part) => part !== '').join(' · ') }
  }
  if (stage.status === 'running') {
    if (segment === undefined) return { text: '进行中…' }
    return { text: segment.done ? `已完成 ${segment.index}/${segment.total} 段` : `第 ${segment.index}/${segment.total} 段 · 进行中…` }
  }
  if (stage.status === 'failed') return { text: segment === undefined ? '失败' : `第 ${segment.index}/${segment.total} 段失败`, tone: 'danger' }
  if (stage.status === 'awaiting') return { text: '待确认' }
  return { text: '' }
}
const liveStageMetaByKey = computed<Record<string, ProcessItemMeta>>(() => Object.fromEntries(
  processing.value.stages.map((stage) => [stage.name, liveStageMeta(stage)])
))
const liveProcessSummary = computed(() => `共 ${processing.value.stages.length} 步`)

const ACTIVITY_BADGES: Record<string, string> = {
  PHONE_FOLLOW_UP: '电话跟进',
  WECHAT_FOLLOW_UP: '微信跟进',
  EMAIL_FOLLOW_UP: '邮件跟进',
  VISIT_FOLLOW_UP: '拜访跟进',
  OTHER_FOLLOW_UP: '其他跟进',
  ONLINE_MEETING: '线上会议',
  OFFLINE_MEETING: '线下会议',
  FOLLOW_UP: '跟进',
}

const activityBadge = computed((): string => {
  const waiting = task.value?.waiting
  const preview = waiting?.confirmation_payload?.kind === 'activity_write'
    ? waiting.confirmation_payload.preview
    : null
  if (preview?.channel_status === 'required') return '待确认类型'
  const kind = preview?.activity_kind || (task.value?.activity_kind ?? '')
  return ACTIVITY_BADGES[kind] ?? ''
})

const interactionBlock = (entry: ChatEntry): InteractionBlock | undefined =>
  entry.ui?.blocks.find((block): block is InteractionBlock => block.type === 'interaction')

const onAssistantInteraction = (entry: ChatEntry, actionId: string, values: JsonObject): void => {
  const block = interactionBlock(entry)
  if (block?.state !== 'ACTIVE' || block.submit_action_id !== actionId || busy.value) return
  if (block.business_action === 'assistant_boundary') {
    const choice = values['choice']
    if (choice === 'CONTINUE' || choice === 'NEW') void chooseBoundary(entry, choice)
    return
  }
  if (block.business_action === 'bi_clarify' || block.business_action === 'loop_threshold_clarify') {
    const choice = values['choice']
    if (typeof choice === 'string' && choice.trim() !== '') {
      void handleClarification(actionId, choice)
    }
    return
  }
  const source = entry.waiting
  if (entry.replayed || source === null || task.value?.public_id !== entry.ownTask?.public_id
    || !isSameWait(source, task.value?.waiting)) return
  if (block.business_action === 'settle_follow_up_disposition') {
    const disposition = task.value?.follow_up_disposition
    if (source.type !== 'FOLLOW_UP_DISPOSITION' || disposition?.status !== 'ACTIVE' || disposition.settling === true) return
  }
  const command = resolveInteractionCommand(block, source, values)
  if (command === null) return
  if (!command.hold) {
    const options: SubmitOptions = command.pickedChoice === null
      ? {}
      : { reuseClientRequestId: reusableRequestId(block, command.pickedChoice), block }
    void submit(command.input, source, options)
    return
  }
  holdAction(actionId)
  void submit(command.input, source).then((started) => {
    if (!started) releaseAction(actionId)
  })
}

/** 「回到确认卡」: the server signs the refused write's card again; nothing is re-organized or written here. */
const reopenConfirmation = async (entry: ChatEntry): Promise<void> => {
  // The notice is read back from the server after the refused turn (so it is 「replayed」), yet it is the
  // live way back: the gate is the focused task, and the server re-checks that the task still qualifies.
  if (busy.value || task.value?.public_id !== entry.ownTask?.public_id) return
  await submit({ kind: 'reopen_confirmation' }, null)
}

const openAssistantEntity = (entity: EntityRef): void => {
  const target = assistantEntityDetailRoute(entity)
  if (target !== null) void router?.push(target)
}

const openAssistantLink = (link: ConversationLink): void => {
  const target = assistantPageRoute(link)
  if (target !== null) void router?.push(target)
}

/** A server-issued action rendered inside a block (notice follow-up, chart drilldown), not the bottom bar. */
const inlineRefinementAction = (entry: ChatEntry, actionId: string): boolean => {
  const ui = entry.ui
  if (ui == null) return false
  return flattenAgentUIBlocks(ui.blocks).some((block) => (
    (block.type === 'chart'
      && (block.categories?.some((category) => category.drilldown_action_id === actionId) ?? false))
    || (block.type === 'notice'
      && (block.actions?.some((action) => action.action_id === actionId && action.type === 'query_refinement') ?? false))
  ))
}

const replyEntryId = (entry: ChatEntry): string | null => {
  const id = entry.serverId
  return id !== undefined && id.endsWith(':reply') ? id.slice(0, -':reply'.length) : null
}

const findAssistantAction = (entry: ChatEntry, actionId: string): AgentUIAction | null => {
  const direct = entry.ui?.suggested_actions.find((action) => action.action_id === actionId)
  if (direct !== undefined) return direct
  for (const block of flattenAgentUIBlocks(entry.ui?.blocks ?? [])) {
    if (block.type === 'notice' || block.type === 'error') {
      const action = block.actions?.find((item) => item.action_id === actionId)
      if (action !== undefined) return action
    }
  }
  return null
}

const askAssistantQuestion = async (label: string): Promise<void> => {
  if (busy.value || inputDisabled.value) return
  inputText.value = label
  await nextTick()
  void submitText()
}

const reanswerEntry = async (entry: ChatEntry, mode: 'again' | 'detailed' | 'brief'): Promise<void> => {
  const entryId = replyEntryId(entry)
  if (entryId === null || conversation.value === null || busy.value) return
  const fingerprint = `reanswer:${entryId}:${mode}`
  const request = {
    conversation_id: conversation.value.public_id,
    entry_id: entryId,
    mode,
    expected_version: conversation.value.version,
    client_request_id: requestKey(fingerprint)
  }
  submitting.value = true
  try {
    const response = await assistantApi.reanswer(request)
    if (applyConversation(response.conversation, false, ++viewRequestSequence)) {
      routing.value = false
      if (response.submission !== null) await runPrepared(response.submission, '')
      else resultPending.value = false
      scrollToBottomForce(true)
    }
  } catch (error) {
    if (isAxiosError(error) && error.response?.status === 409) {
      await refreshConversation()
    } else {
      historyError.value = REJECTED_SUBMIT_MESSAGE
    }
  } finally {
    routing.value = false
    submitting.value = false
  }
}

/** 提交后只说结果和去哪看；「我的偏好」是顶栏菜单里打开那个弹窗的名字。 */
const METRIC_REQUEST_TOASTS: Readonly<Record<MetricRequestView['status'], string>> = {
  PENDING: '已提交，处理结果在「我的偏好」里看',
  APPROVED: '这个口径已生效，助手下次按它计算',
  REJECTED: '这条申请没有通过，原因在「我的偏好」里看',
  RETIRED: '这条口径已停用，助手会恢复询问'
}
const requestMetricRegistration = async (entry: ChatEntry, actionId: string): Promise<void> => {
  const entryId = replyEntryId(entry)
  if (entryId === null || conversation.value === null || busy.value) return
  try {
    const created = await assistantApi.createMetricRequest({
      conversation_id: conversation.value.public_id,
      entry_id: entryId,
      action_id: actionId,
      client_request_id: requestKey(`metric-request:${entryId}:${actionId}`)
    })
    toast.success(METRIC_REQUEST_TOASTS[created.status])
    await refreshConversation()
  } catch {
    historyError.value = '指标登记申请没有提交成功，请稍后再试。'
  }
}

const focusAssistantTask = async (actionId: string): Promise<void> => {
  const prefix = 'focus_task_'
  if (!actionId.startsWith(prefix) || conversation.value === null || busy.value) return
  const taskId = actionId.slice(prefix.length)
  try {
    const response = await assistantApi.focusConversation(taskId, conversation.value.version, conversation.value.public_id)
    if (applyConversation(response.conversation, false, ++viewRequestSequence)) {
      await refreshConversation()
      scrollToBottomForce(true)
    }
  } catch {
    await refreshConversation()
  }
}

const reanswerActions = (entry: ChatEntry): AgentUIAction[] => (
  entry.ui?.suggested_actions.filter((action) => action.type === 'reanswer') ?? []
)

const hasReanswerMenu = (entry: ChatEntry): boolean => reanswerActions(entry).length > 0
const isTracedLoopErrorEntry = (entry: ChatEntry): boolean => (
  entry.ui?.metadata.route === 'QUERY'
  && entryBlocks(entry).some((block) => block.type === 'process')
  && entryBlocks(entry).some((block) => block.type === 'error')
)
const hasMessageActions = (entry: ChatEntry): boolean => (
  hasReanswerMenu(entry) || (isTracedLoopErrorEntry(entry) && replyEntryId(entry) !== null)
)
// 「这一轮的记录」：整段会话只有一个抽屉，记下打开的是哪条回答。
const traceTarget = shallowRef<{ entryId: string; conversationId: string } | null>(null)
const traceOpen = computed({
  get: (): boolean => traceTarget.value !== null,
  set: (open: boolean): void => { if (!open) traceTarget.value = null },
})
const openTrace = (entry: ChatEntry): void => {
  const entryId = replyEntryId(entry)
  const view = conversation.value
  if (entryId === null || view === null) return
  traceTarget.value = { entryId, conversationId: view.public_id }
}

const editReask = (entry: ChatEntry): void => {
  const index = entries.value.indexOf(entry)
  for (let cursor = index - 1; cursor >= 0; cursor -= 1) {
    const candidate = entries.value[cursor]
    const question = candidate?.reaskText ?? candidate?.text ?? ''
    if (candidate !== undefined && candidate.role === 'user' && question.trim() !== '') {
      inputText.value = question
      void nextTick(() => {
        syncComposerHeight()
        getComposerEl()?.focus({ preventScroll: true })
      })
      return
    }
  }
}
const onAssistantAction = (entry: ChatEntry, actionId: string): void => {
  const action = findAssistantAction(entry, actionId)
  if (action?.type === 'query_refinement' || inlineRefinementAction(entry, actionId)) {
    void handleRefinement(actionId)
    return
  }
  if (action?.type === 'reopen_confirmation') {
    void reopenConfirmation(entry)
    return
  }
  if (action?.type === 'ask_question') {
    void askAssistantQuestion(action.label)
    return
  }
  if (action?.type === 'reanswer') {
    void reanswerEntry(entry, action.mode)
    return
  }
  if (action?.type === 'request_metric_registration') {
    void requestMetricRegistration(entry, actionId)
    return
  }
  if (action?.type === 'focus_task') {
    void focusAssistantTask(actionId)
    return
  }
  if (action?.type === 'open_page') {
    if (action.page === 'ai_config') {
      void router?.push('/settings/ai')
    } else if (action.page === 'customer_activities') {
      const customerId = action.customer_public_id
      if (customerId != null && isCustomerPublicId(customerId)) {
        void router?.push(customerDetailRoute(customerId, { tab: 'followup' }))
      } else {
        void router?.push('/customers')
      }
    }
    return
  }
  void retryRootFailure(entry, actionId)
}

const openVerifyRoute = (route: VerifyRoute): void => {
  if (router == null) return
  if (typeof router.hasRoute === 'function' && !router.hasRoute(route.name)) return
  void router.push({ name: route.name, query: route.query })
}

const showExplicitNone = (entry: ChatEntry): boolean => {
  const block = interactionBlock(entry)
  return block?.type === 'interaction'
    && block.state === 'ACTIVE'
    && block.business_action === 'collect_field'
    && block.fields[0]?.key === 'next_action'
}

const entryBlocks = (entry: ChatEntry): AgentUIRenderableBlock[] => flattenAgentUIBlocks(entry.ui?.blocks ?? [])
const isUnknownResult = (entry: ChatEntry): boolean => entryBlocks(entry).some((block) =>
  (block.type === 'error' && block.code === 'UNKNOWN_COMMIT_RESULT')
  || (block.type === 'notice' && block.title === '结果待核对'))
const hasErrorUi = (entry: ChatEntry): boolean => entryBlocks(entry).some((block) => block.type === 'error')
const isEntryUnknownCommit = (entry: ChatEntry): boolean => {
  if (isUnknownResult(entry)) return true
  if (!reconciliationRequired.value || task.value === null) return false
  return entry.ownTask?.public_id === task.value.public_id && interactionBlock(entry) !== undefined
}
const isAuthoritativeWrite = (entry: ChatEntry): boolean => {
  if (entry.role !== 'assistant' || entry.outcome === 'failure' || isUnknownResult(entry) || hasErrorUi(entry)) return false
  if (reconciliationRequired.value && task.value !== null && entry.ownTask?.public_id === task.value.public_id) return false
  if (entry.outcome === 'activity_written') return true
  return entryBlocks(entry).some((block) =>
    (block.type === 'action_result' && block.status === 'SUCCESS')
    || (block.type === 'notice' && block.title === '本次跟进已写入'))
}
const activityProjectionId = (entry: ChatEntry): string | null => {
  if (entry.projection?.activity_public_id != null) return entry.projection.activity_public_id
  if (entry.outcome !== 'activity_written') return null
  const receipt = entry.ownTask?.committed.find((item) => item.kind === 'customer_activity')
  return receipt?.kind === 'customer_activity' ? receipt.public_id : null
}

const dispositionProjection = (entry: ChatEntry): NonNullable<ConversationProjection['disposition']> | null => {
  if (entry.role !== 'assistant' || entry.outcome === 'failure' || entry.outcome === 'activity_written' || isUnknownResult(entry) || hasErrorUi(entry)) return null
  if (entry.projection?.disposition != null) return entry.projection.disposition
  const currentTask = entry.ownTask
  const payload = currentTask?.follow_up_disposition
  if (currentTask == null || payload == null) return null
  if (currentTask.waiting?.type !== 'FOLLOW_UP_DISPOSITION' && entry.outcome !== 'follow_up_disposition') return null
  if (payload.batch_id == null || payload.batch_id === '') return null
  return {
    task_public_id: currentTask.public_id,
    batch_id: payload.batch_id,
    item_ids: payload.items.map((item) => item.item_id),
    card_role: payload.status === 'DONE' ? 'FINAL' : currentTask.waiting?.type === 'FOLLOW_UP_DISPOSITION' ? 'CURRENT' : 'NONE',
    version: currentTask.version,
  }
}

const dispositionCovers = (carrier: ChatEntry, source: ChatEntry): boolean => {
  const carrierProjection = dispositionProjection(carrier)
  const sourceProjection = dispositionProjection(source)
  if (carrierProjection == null || sourceProjection == null || carrierProjection.card_role === 'NONE') return false
  if (carrierProjection.task_public_id !== sourceProjection.task_public_id || carrierProjection.batch_id !== sourceProjection.batch_id) return false
  const carrierProjectionIds = carrierProjection.item_ids.filter((id) => id.trim() !== '')
  const sourceProjectionIds = sourceProjection.item_ids.filter((id) => id.trim() !== '')
  if (carrierProjectionIds.length === 0 || sourceProjectionIds.length === 0
    || carrierProjectionIds.length !== carrierProjection.item_ids.length
    || sourceProjectionIds.length !== sourceProjection.item_ids.length
    || new Set(carrierProjectionIds).size !== carrierProjectionIds.length
    || new Set(sourceProjectionIds).size !== sourceProjectionIds.length
    || sourceProjectionIds.some((id) => !carrierProjectionIds.includes(id))) return false
  const carrierItems = new Map(carrier.ownTask?.follow_up_disposition?.items.map((item) => [item.item_id, item]) ?? [])
  const sourceItems = source.ownTask?.follow_up_disposition?.items
  if (sourceItems == null || sourceItems.length === 0) return false
  for (const sourceItem of sourceItems) {
    if (!sourceItem.item_id.trim() || sourceItem.task_public_id == null || !sourceItem.task_public_id.trim()) return false
    const target = carrierItems.get(sourceItem.item_id)
    if (target == null || target.task_public_id == null || target.task_public_id !== sourceItem.task_public_id) return false
    if (['complete', 'hold', 'skip', 'failed', 'unknown'].includes(sourceItem.state)
      && (target.state !== sourceItem.state || (target.result_title ?? null) !== (sourceItem.result_title ?? null)
        || (target.result_message ?? null) !== (sourceItem.result_message ?? null))) return false
    if (((sourceItem.evidence_quote ?? '') !== '' && target.evidence_quote !== sourceItem.evidence_quote)
      || ((sourceItem.evidence_reason ?? '') !== '' && target.evidence_reason !== sourceItem.evidence_reason)) return false
  }
  return true
}

const dispositionRoleRank = (role: NonNullable<ConversationProjection['disposition']>['card_role']): number =>
  role === 'FINAL' ? 2 : role === 'CURRENT' ? 1 : 0
const compareCardEntries = (left: ChatEntry, right: ChatEntry): number => {
  const leftProjection = dispositionProjection(left)
  const rightProjection = dispositionProjection(right)
  const roleOrder = dispositionRoleRank(leftProjection?.card_role ?? 'NONE') - dispositionRoleRank(rightProjection?.card_role ?? 'NONE')
  if (roleOrder !== 0) return roleOrder
  const versionOrder = (leftProjection?.version ?? 0) - (rightProjection?.version ?? 0)
  if (versionOrder !== 0) return versionOrder
  const timeOrder = (left.at?.getTime() ?? 0) - (right.at?.getTime() ?? 0)
  if (timeOrder !== 0) return timeOrder
  const serverOrder = (left.serverId ?? '').localeCompare(right.serverId ?? '')
  if (serverOrder !== 0) return serverOrder
  return left.id - right.id
}
const compareAnchorEntries = (left: ChatEntry, right: ChatEntry): number => {
  const leftVersion = dispositionProjection(left)?.version ?? left.ownTask?.version ?? 0
  const rightVersion = dispositionProjection(right)?.version ?? right.ownTask?.version ?? 0
  if (leftVersion !== rightVersion) return leftVersion - rightVersion
  const timeOrder = (left.at?.getTime() ?? 0) - (right.at?.getTime() ?? 0)
  if (timeOrder !== 0) return timeOrder
  const serverOrder = (left.serverId ?? '').localeCompare(right.serverId ?? '')
  if (serverOrder !== 0) return serverOrder
  return left.id - right.id
}

const recomputeProjectionCoverage = (): void => {
  const activityGroups = new Map<string, ChatEntry[]>()
  const dispositionGroups = new Map<string, ChatEntry[]>()
  for (const entry of entries.value) {
    const wasCovered = entry.projection?.visibility === 'COVERED'
    if (wasCovered && entry.projection != null) {
      entry.projection = { ...entry.projection, visibility: 'VISIBLE', covered_by: null }

    }
    if (entry.role !== 'assistant') continue
    const block = interactionBlock(entry)
    if (block?.state === 'ACTIVE' && entry.ui != null) {
      const current = task.value
      const isCurrent = block.business_action === 'assistant_boundary'
        ? entry.boundary != null && entry.boundary.entry_id === conversation.value?.pending_choice?.entry_id
        : block.business_action === 'bi_clarify' || block.business_action === 'loop_threshold_clarify'
          ? entry === entries.value[entries.value.length - 1]
          : !entry.replayed && current?.status === 'ACTIVE' && current.public_id === entry.ownTask?.public_id
            && entry.waiting != null && isSameWait(entry.waiting, current.waiting)
      const disposition = current?.follow_up_disposition
      const isDisposition = block.business_action === 'settle_follow_up_disposition'
      if (!isCurrent || (isDisposition && (disposition?.status !== 'ACTIVE' || disposition.settling === true))) {
        entry.replayed = true
        entry.ui = { ...entry.ui, blocks: entry.ui.blocks.map((candidate) => candidate === block ? {
          ...block, state: 'READ_ONLY', submit_action_id: null, submit_on_select: false, allow_cancel: false,
          secondary_action: null, cancel_reasons: [], options: block.options.map((option) => ({ ...option, disabled: true }))
        } : candidate) }
      }
    }
    const activityId = activityProjectionId(entry)
    if (activityId != null && isAuthoritativeWrite(entry)) {
      entry.projection = { ...(entry.projection ?? {}), visibility: 'VISIBLE', activity_public_id: activityId, covered_by: null }
      const group = activityGroups.get(activityId) ?? []
      group.push(entry)
      activityGroups.set(activityId, group)
    }
    const disposition = dispositionProjection(entry)
    if (disposition != null) {
      entry.projection = { ...(entry.projection ?? {}), visibility: 'VISIBLE', disposition, covered_by: null }
      const key = `${disposition.task_public_id}:${disposition.batch_id}`
      const group = dispositionGroups.get(key) ?? []
      group.push(entry)
      dispositionGroups.set(key, group)
    }
  }
  for (const group of activityGroups.values()) {
    const carrier = [...group].sort((left, right) => (right.at?.getTime() ?? 0) - (left.at?.getTime() ?? 0) || right.id - left.id)[0]
    if (carrier === undefined) continue
    for (const entry of group) if (entry !== carrier && entry.projection != null) {
      entry.projection = { ...entry.projection, visibility: 'COVERED', covered_by: carrier.serverId ?? String(carrier.id) }
    }
  }
  for (const group of dispositionGroups.values()) {
    const latest = [...group].sort((left, right) => compareCardEntries(right, left))
      .find((entry) => dispositionProjection(entry)?.card_role !== 'NONE')
    if (latest === undefined) continue
    const latestIsLive = interactionBlock(latest)?.state === 'ACTIVE'
    const anchor = latestIsLive
      ? latest
      : ([...group]
        .filter((entry) => entry === latest || (interactionBlock(entry)?.state !== 'ACTIVE' && dispositionCovers(latest, entry)))
        .sort(compareAnchorEntries)[0] ?? latest)
    if (anchor !== latest) {
      const latestDisposition = dispositionProjection(latest)
      if (latest.ownTask != null) {
        anchor.ownTask = anchor.ownTask != null
          ? {
            ...anchor.ownTask,
            follow_up_disposition: latest.ownTask.follow_up_disposition,
            status: latest.ownTask.status,
            waiting: latest.ownTask.waiting,
          }
          : latest.ownTask
      }
      anchor.waiting = latest.waiting
      if (latest.text !== '') anchor.text = latest.text
      anchor.outcome = 'follow_up_disposition'
      if (latest.ui != null) anchor.ui = latest.ui
      if ((latest.links?.length ?? 0) > 0) anchor.links = latest.links
      if (anchor.projection != null && latestDisposition != null) {
        anchor.projection = {
          ...anchor.projection,
          visibility: 'VISIBLE',
          covered_by: null,
          disposition: {
            ...latestDisposition,
            version: anchor.ownTask?.version ?? anchor.projection.disposition?.version ?? latestDisposition.version,
          },
        }
      }
    }
    for (const entry of group) {
      if (entry !== anchor && entry.projection != null && (entry === latest || dispositionCovers(latest, entry))) {
        entry.projection = { ...entry.projection, visibility: 'COVERED', covered_by: anchor.serverId ?? String(anchor.id) }
      }
    }
  }
}
const noteEpisodeMessages = (): void => {
  if (processing.value.episode === 0) return
  const baseline = new Set(processing.value.baselineIds)
  let sawFailure = false
  let sawUnknown = false
  for (const entry of entries.value) {
    if (entry.serverId === undefined || baseline.has(entry.serverId)) continue
    if (isAuthoritativeWrite(entry)) {
      processing.value.authoritativeWrite = true
      continue
    }
    if (isUnknownResult(entry)) sawUnknown = true
    else if (entry.role === 'assistant' && entry.outcome === 'failure') sawFailure = true
  }
  if (processing.value.authoritativeWrite) return
  if (sawUnknown) processing.value.settlement = 'unknown'
  else if (sawFailure) processing.value.settlement = 'failed'
}

const applyConversation = (view: ConversationView, older = false, requestOrder = ++viewRequestSequence): boolean => {
  if (disposed) return false
  if (!older && conversation.value !== null && (view.version < conversation.value.version
    || (view.version === conversation.value.version && requestOrder < appliedViewRequest)
    || (task.value?.public_id === view.focused_task?.public_id
      && (view.focused_task?.version ?? 0) < (task.value?.version ?? 0)))) return false
  const isInitialLoad = conversation.value === null
  historyError.value = ''
  loadFailure.value = null
  stopLoadRetry()
  if (!older) {
    appliedViewRequest = requestOrder
    if (task.value?.public_id !== view.focused_task?.public_id) {
      suppressConversationResume.value = false
      navigationVersion += 1
      recoveryToken += 1
      reconcileToken += 1
      stopAutoRecovery()
      stopAutoReconcile(true)
      recoveryNotice.value = ''
      reconcileNotWrittenNotice.value = ''
      pendingResumeFailed.value = false
      autoResumeAttemptedVersion = null
      unacceptedText.value = ''
      routing.value = false
      pendingRequest.value = null
      processingRecovery.value = null
      reprocessAllowed.value = false
      reprocessTarget.value = null
      resultPending.value = false
      submitting.value = false
      endProcessing()
      resetProcessingEpisode()
    }
    conversation.value = view
    task.value = view.focused_task
    reconcileUnknownResult(view.focused_task)
  }
  if (older || !historyExtended) olderCursor.value = view.older_cursor
  const preserved = entries.value.filter((entry) => entry.serverId !== undefined && !entry.serverId.startsWith('current:'))
  const preservedByServerId = new Map<string, ChatEntry>()
  for (const entry of preserved) {
    if (entry.serverId !== undefined) preservedByServerId.set(entry.serverId, entry)
  }
  const mapped = view.messages.map((message) => {
    const existing = preservedByServerId.get(message.id)
    if (existing !== undefined) {
      if (older) return existing
      existing.role = message.role
      existing.text = message.text
      existing.waiting = message.task?.waiting ?? null
      existing.ownTask = message.task
      existing.boundary = message.boundary
      existing.at = new Date(message.at)
      existing.replayed = true
      existing.outcome = message.outcome ?? undefined
      existing.ui = message.role === 'assistant' ? message.ui : null
      existing.links = message.links
      existing.attachments = message.attachments
      existing.projection = message.projection ?? null
      existing.explicitAction = message.explicit_action ?? null
      existing.records = message.records ?? []
      existing.reaskText = message.reask_text ?? undefined
      existing.mergedWriteCard = message.merged_write_card
      return existing
    }
    const animateEnter = !isInitialLoad && !older && message.role === 'assistant' && message.outcome !== 'task_completed'
    return shallowReactive<ChatEntry>({
      id: ++seq.value, serverId: message.id, role: message.role, text: message.text,
      waiting: message.task?.waiting ?? null, ownTask: message.task, boundary: message.boundary,
      at: new Date(message.at), replayed: true, animateEnter, outcome: message.outcome ?? undefined,
      ui: message.role === 'assistant' ? message.ui : null, links: message.links,
      attachments: message.attachments,
      projection: message.projection ?? null,
      explicitAction: message.explicit_action ?? null,
      records: message.records ?? [],
      reaskText: message.reask_text ?? undefined,
      mergedWriteCard: message.merged_write_card,
    })
  })
  ensureAttachmentPreviews(mapped)
  const incomingIds = new Set(mapped.map((entry) => entry.serverId))
  const preservedIds = new Set(preserved.map((entry) => entry.serverId))
  const uniqueMapped: ChatEntry[] = []
  const seenMapped = new Set<string | undefined>()
  for (const entry of mapped) {
    if (entry.serverId !== undefined && seenMapped.has(entry.serverId)) continue
    seenMapped.add(entry.serverId)
    uniqueMapped.push(entry)
  }
  const merged = older
    ? [...uniqueMapped.filter((entry) => entry.serverId === undefined || !preservedIds.has(entry.serverId)), ...preserved]
    : [...preserved.filter((entry) => !incomingIds.has(entry.serverId)), ...uniqueMapped]
  const completionIds = new Map<string | undefined, number>()
  for (const entry of merged) {
    if (entry.outcome === 'task_completed') completionIds.set(entry.ownTask?.public_id ?? entry.serverId, entry.id)
  }
  entries.value = shallowReactive(merged.filter((entry) => entry.outcome !== 'task_completed'
    || completionIds.get(entry.ownTask?.public_id ?? entry.serverId) === entry.id))
  const current = task.value
  if (current?.status === 'ACTIVE' && current.waiting != null && !reconciliationRequired.value) {
    const matching = entries.value.filter((entry) => entry.role === 'assistant' && entry.boundary == null
      && entry.outcome !== 'failure' && entry.ownTask?.public_id === current.public_id
      && entry.waiting != null && isSameWait(entry.waiting, current.waiting))
    const candidate = matching.reverse().find((entry) => interactionBlock(entry)?.state === 'ACTIVE')
    if (candidate !== undefined) {
      candidate.ownTask = current
      candidate.replayed = false
    } else if (!matching.some((entry) => interactionBlock(entry) !== undefined)) {
      pushEntry('assistant', current.waiting.prompt, current.waiting, false, undefined, !isInitialLoad && !older)
      const added = entries.value[entries.value.length - 1]
      if (added !== undefined) added.serverId = `current:${current.public_id}:${current.version}`
    }
  }
  recomputeProjectionCoverage()
  if (!older && current !== null) adoptProcessingTurn(current)
  // A confirmed not-saved send leaves the stale busy entry for the same-key resend to resume.
  if (!older && canResumeConversation.value && !reconciliationRequired.value && lostSend.value?.phase !== 'not_saved') {
    resultPending.value = true
  }
  if (!older) noteEpisodeMessages()
  if (!older) {
    if (isInitialLoad) scrollToLatestTurnOrBottom(true)
    else scrollIfPinned(true)
  }
  return true
}

const scheduleLoadRetry = (attempt: number, waitForNetwork: boolean): void => {
  if (disposed) return
  stopLoadRetry()
  offlineSyncNeeded.value = waitForNetwork
  const token = loadRetryToken
  loadRetryTimer = setTimeout(() => {
    loadRetryTimer = null
    if (disposed || token !== loadRetryToken) return
    void (conversation.value !== null ? refreshConversation(attempt + 1) : loadConversation(attempt + 1))
  }, nextBackoffDelay(WEAK_NETWORK_DELAYS_MS, attempt))
}

/** Shows the class-specific copy, logs the cause, and retries only what a retry can fix. */
const handleLoadFailure = (error: unknown, phase: 'open' | 'refresh', attempt: number): void => {
  const online = navigator.onLine
  const failure = classifyConversationLoadError(error, online)
  const policy = CONVERSATION_LOAD_POLICIES[failure.kind]
  loadFailure.value = failure
  historyError.value = policy.title
  const payload = {
    phase, classification: failure.kind, status: failure.status, error_code: failure.errorCode,
    issue_paths: failure.issuePaths, online, attempt,
  }
  // eslint-disable-next-line no-console -- the cause must stay visible in DevTools even when the remote logger cannot flush
  console.error('[SalesAssistant] conversation_load_failed', payload)
  void import('@/utils/logger').then(({ logger }) => {
    logger.error('[SalesAssistant]', 'conversation_load_failed', payload)
  }).catch(() => undefined)
  if (policy.autoRetries === null || attempt < policy.autoRetries) scheduleLoadRetry(attempt, failure.kind === 'network')
  else stopLoadRetry()
}

const refreshConversation = async (attempt = 0): Promise<boolean> => {
  const order = ++viewRequestSequence
  const navigation = navigationVersion
  try {
    const view = await assistantApi.getConversation(activeConversationId())
    if (navigation === navigationVersion) applyConversation(view, false, order)
    return true
  } catch (error) {
    if (!disposed && navigation === navigationVersion && order >= appliedViewRequest) handleLoadFailure(error, 'refresh', attempt)
    return false
  }
}

const loadOlder = async (): Promise<void> => {
  if (olderCursor.value === null || submitting.value) return
  submitting.value = true
  const cursor = olderCursor.value
  try {
    const page = await assistantApi.getConversation(activeConversationId(), cursor)
    historyExtended = true
    await preservePositionAcrossPrepend(() => {
      applyConversation(page, true)
    })
  }
  catch { if (!disposed) historyError.value = '更早的对话暂时无法加载，请重试。' }
  finally { submitting.value = false }
}

// Leaving the page never stops a turn: the layout announces the result, and coming back reads
// the turn from its last event instead of restarting it. The hand-off names its conversation so the
// announcement opens that conversation, not whichever one is newest.
const inFlightTurn = (): BackgroundTurn | null => {
  const pending = processingRecovery.value ?? pendingRequest.value
  const conversationId = conversation.value?.public_id
  if (pending === null || pending.turnId === '' || conversationId === undefined) return null
  return { conversationId, targetId: pending.targetId, turnId: pending.turnId }
}
const reattachProcessingTurn = (): void => {
  if (disposed || processingRecovery.value === null) return
  void startAutoRecovery(
    processingRecovery.value,
    recoveryWeakNetwork.value ? WEAK_NETWORK_NOTICE : '已受理，正在确认处理结果'
  )
}
const onVisibilityChange = (): void => {
  if (document.visibilityState !== 'visible') return
  if (offlineSyncNeeded.value) void reloadConversationNow()
  reattachProcessingTurn()
}
const onOnline = (): void => {
  if (disposed) return
  if (offlineSyncNeeded.value) void reloadConversationNow()
  reattachProcessingTurn()
  if (reconciliationRequired.value && reconcilePhase.value === 'unconfirmed') void manualReconcileCheck()
  if (lostSend.value?.phase === 'unconfirmed') void checkLostSend()
  if (canResumeConversation.value && !reconciliationRequired.value && processingRecovery.value === null && lostSend.value === null) {
    void tryAutoResumePending(true)
  }
}
onActivated(() => {
  restoreScrollPosition()
  const activatedConversationId = conversation.value?.public_id
  if (activatedConversationId !== undefined) reclaimAssistantTurn(activatedConversationId)
  refreshPendingSummary()
  if (offlineSyncNeeded.value) void reloadConversationNow()
  reattachProcessingTurn()
})
onDeactivated(() => {
  captureScrollPosition()
  const turn = inFlightTurn()
  if (turn !== null) handOffAssistantTurn(turn)
  mobileComposerExpanded.value = false
  mobileKeyboardOpen.value = false
  mobileKeyboardInset.value = 0
  setMobileNavHidden(false)
})
document.addEventListener('visibilitychange', onVisibilityChange)
window.addEventListener('online', onOnline)
onUnmounted(() => {
  document.removeEventListener('visibilitychange', onVisibilityChange)
  window.removeEventListener('online', onOnline)
  // Switching conversations remounts this component; work already accepted keeps running in the background.
  const turn = inFlightTurn()
  if (turn !== null) handOffAssistantTurn(turn)
})

// Retries keep the current screen and error in place; only the very first open shows the skeleton.
const loadConversation = async (attempt = 0): Promise<boolean> => {
  const order = ++viewRequestSequence
  try {
    const opened = props.conversationId !== null && props.conversationId !== undefined
      ? await assistantApi.getConversation(props.conversationId)
      : await assistantApi.openConversation()
    if (!disposed) loadingConversation.value = false
    applyConversation(opened, false, order)
    emit('opened', opened.public_id)
    // This chat now owns the conversation's turn and shows its result itself (a keyed remount never
    // reaches onActivated), so the layout must not announce it again later.
    reclaimAssistantTurn(opened.public_id)
    // The page context is consumed once per mount; a reload without the stash simply shows none.
    pageContextRecord.value = takeContextRecord()
    applyPendingSearchPrompt()
    refreshPendingSummary()
    if (props.focusTaskId !== undefined && props.focusTaskId !== null) void bringTaskIntoView(props.focusTaskId)
    if (processingRecovery.value !== null) await recoverProcessingTurn()
    else if (canResumeConversation.value && !reconciliationRequired.value && lostSend.value === null) {
      void tryAutoResumePending(false)
    }
    return true
  } catch (error) {
    if (!disposed) handleLoadFailure(error, 'open', attempt)
    return false
  } finally { if (!disposed) loadingConversation.value = false }
}
const reloadConversationNow = (): Promise<boolean> => {
  stopLoadRetry()
  return conversation.value !== null ? refreshConversation() : loadConversation()
}
const runLoadFailureAction = async (): Promise<void> => {
  if (loadFailurePolicy.value?.action === 'reload') {
    window.location.reload()
    return
  }
  if (retryingLoad.value) return
  retryingLoad.value = true
  try { await reloadConversationNow() } finally { if (!disposed) retryingLoad.value = false }
}
// Module E: conversation frame (CRM-294) — pending summary, waiting hint, task navigation, saved questions, feedback.
const pendingStore = getActivePinia() !== undefined ? useAssistantPendingStore() : null
const refreshPendingSummary = (): void => {
  void pendingStore?.fetchSummary()
}
// A write hand-off creates its card inside the request that claimed the send, so the conversation version
// does not move again when the card appears: the focused card is the other signal that pending changed.
watch(
  [
    (): number | undefined => conversation.value?.version,
    (): string | null => conversation.value?.focused_task?.public_id ?? null,
  ],
  refreshPendingSummary
)
const onConversationRenamed = (title: string): void => {
  if (conversation.value !== null) conversation.value = { ...conversation.value, title }
}
const scrollToTask = async (taskPublicId: string): Promise<void> => {
  await nextTick()
  const root = getComposerEl()?.closest('[data-assistant-root]')
  root?.querySelector<HTMLElement>(`[data-assistant-task-id="${taskPublicId}"]`)
    ?.scrollIntoView({ block: 'center', behavior: 'smooth' })
}
const BUSY_CARD_HINT = '正在处理上一条，处理完再打开这张卡片。'
const CARD_FOCUS_FAILED = '这张卡片暂时打不开，请稍后再试。'
/** Bring one waiting card of this conversation into view: focus it first when it is not the live card. */
const bringTaskIntoView = async (taskPublicId: string): Promise<void> => {
  if (conversation.value === null) return
  if (conversation.value.focused_task?.public_id !== taskPublicId) {
    if (busy.value) {
      toast.warning(BUSY_CARD_HINT)
      return
    }
    try {
      const response = await assistantApi.focusConversation(taskPublicId, conversation.value.version, conversation.value.public_id)
      applyConversation(response.conversation, false, ++viewRequestSequence)
    } catch (error) {
      // The server refused (a stale version, a turn that just started): say why instead of scrolling to a dead card.
      toast.error(assistantApiErrorDetail(error, CARD_FOCUS_FAILED))
      await refreshConversation()
    }
  }
  await scrollToTask(taskPublicId)
}
const openPendingScope = async (scope: AssistantPendingScope): Promise<void> => {
  const summary = pendingStore?.summary ?? null
  if (summary === null || conversation.value === null) return
  const item = scope === 'all' ? summary.items[0] : summary.items.find((candidate) => candidate.kind === scope)
  if (item === undefined) return
  if (item.conversation_public_id !== conversation.value.public_id) {
    emit('switch-conversation', { kind: 'id', conversationId: item.conversation_public_id, taskPublicId: item.task_public_id })
    return
  }
  await bringTaskIntoView(item.task_public_id)
}
// 「我的问法」: personal saved questions, reached from the bottom half of the `/` menu.
const savedQuestions = shallowRef<SavedQuestionView[]>([])
const savedQuestionsLoading = ref(false)
const savedQuestionsFailed = ref(false)
const saveQuestionOpen = ref(false)
const loadSavedQuestions = async (): Promise<void> => {
  savedQuestionsLoading.value = true
  try {
    savedQuestions.value = await assistantSettingsApi.listSavedQuestions()
    savedQuestionsFailed.value = false
  } catch {
    // Unlike a short list, a failed load says so and offers a retry, like the history popover.
    savedQuestionsFailed.value = true
  } finally {
    if (!disposed) savedQuestionsLoading.value = false
  }
}
watch(slashOpen, (open) => {
  if (open && savedQuestions.value.length === 0 && !savedQuestionsLoading.value) void loadSavedQuestions()
})
const filteredSavedQuestions = computed<readonly SavedQuestionView[]>(() => {
  const q = slashQuery.value.trim().toLowerCase()
  if (q === '') return savedQuestions.value
  return savedQuestions.value.filter((question) => question.title.toLowerCase().includes(q) || question.content.toLowerCase().includes(q))
})
const openSaveQuestion = (): void => {
  // Before the dialog prefills from the composer: a lone 「/」 must not become the saved question.
  consumeSlashTrigger()
  closeSlashPopover()
  saveQuestionOpen.value = true
}
/** The question to offer for saving: what is typed, else the last thing the rep asked. */
const lastAskedText = computed(() => {
  const typed = inputText.value.trim()
  if (typed !== '') return typed
  for (let index = visibleEntries.value.length - 1; index >= 0; index -= 1) {
    const entry = visibleEntries.value[index]
    if (entry !== undefined && entry.role === 'user' && entry.explicitAction === null && entry.text.trim() !== '') return entry.text.trim()
  }
  return ''
})
const onQuestionSaved = (question: SavedQuestionView): void => {
  savedQuestionsFailed.value = false
  savedQuestions.value = [question, ...savedQuestions.value.filter((item) => item.public_id !== question.public_id)]
  toast.success(`已存为问法：${question.title}`)
}
const useSavedQuestion = (question: SavedQuestionView): void => {
  closeSlashPopover()
  applyEmptySuggestion(question.content)
}
const deleteSavedQuestion = async (question: SavedQuestionView): Promise<void> => {
  const confirmed = await confirmDialog(`删掉问法「${question.title}」？`, '删除问法', { confirmText: '删除', cancelText: '取消', variant: 'destructive' })
  if (!confirmed) return
  try {
    await assistantSettingsApi.deleteSavedQuestion(question.public_id)
    savedQuestions.value = savedQuestions.value.filter((item) => item.public_id !== question.public_id)
  } catch {
    toast.error('问法没有删除成功，请稍后再试。')
  }
}
// Answer feedback (CRM-294): 「每次问我」 asks before anything is shared; 「不分享」 never shares.
const recordFeedback = async (entry: ChatEntry, rating: 'useful' | 'not_useful'): Promise<void> => {
  const entryId = replyEntryId(entry)
  const view = conversation.value
  if (entryId === null || view === null) return
  let shareConsent = false
  if (rating === 'not_useful') {
    try {
      const preference = await assistantSettingsApi.getPreferences()
      if (preference.feedback_sharing === 'ask') {
        shareConsent = await confirmDialog('把这段对话分享给团队，用于改进助手？', '分享这段对话', { confirmText: '分享', cancelText: '不分享' })
      }
    } catch {
      // The preference could not be read: keep the feedback private.
    }
  }
  try {
    await assistantConversationsApi.recordFeedback(entryId, { conversation_id: view.public_id, rating, share_consent: shareConsent })
    toast.success(rating === 'useful' ? '已记下：有用' : '已记下：没用')
  } catch {
    toast.error('反馈没有提交成功，请稍后再试。')
  }
}
void loadConversation()
</script>

<template>
  <div
    class="mx-auto flex h-full min-h-0 w-full min-w-0 max-w-[var(--assistant-column)] flex-col overflow-hidden"
    :class="{ 'assistant-root--mobile-context': showMobileContext }"
    data-assistant-root
  >
    <AssistantTopBar
      v-if="conversation !== null"
      class="mb-space-2 shrink-0"
      :conversation-id="conversation.public_id"
      :title="conversation.title ?? null"
      :version="conversation.version"
      :pending-total="pendingStore?.summary?.total ?? 0"
      @renamed="onConversationRenamed"
      @deleted="emit('switch-conversation', { kind: 'latest' })"
      @new-conversation="emit('switch-conversation', { kind: 'new' })"
      @select="(publicId: string) => emit('switch-conversation', { kind: 'id', conversationId: publicId })"
      @open-pending="openPendingScope"
      @preferences-changed="void refreshConversation()"
    />
    <FeedbackAlert
      v-if="historyErrorFeedback"
      class="mb-space-2 shrink-0"
      density="compact"
      :error="historyErrorFeedback"
    >
      <template #actions>
        <Button type="button" variant="outline" size="sm" :disabled="submitting" :loading="retryingLoad" @click="runLoadFailureAction">{{ loadFailurePolicy?.actionLabel ?? '重试连接' }}</Button>
      </template>
    </FeedbackAlert>

    <DataViewStatePanel v-if="loadingConversation" class="flex-1" state="loading" loading-type="list" :loading-rows="3" />

    <div v-else class="relative flex min-h-0 flex-1 flex-col">
      <div ref="scrollId" class="relative min-h-0 flex-1 overflow-y-auto pr-space-1" @scroll="onScroll">
      <div class="assistant-message-list flex flex-col py-space-2 sm:min-h-full">
        <Button v-if="olderCursor !== null" variant="ghost" size="sm" class="self-start max-[767px]:min-h-touch-target" :disabled="submitting" @click="loadOlder">查看更早对话</Button>
        <div
          v-if="visibleEntries.length === 0 && !historyError"
          class="flex flex-col items-center gap-space-4 py-space-4 sm:flex-1 sm:justify-center"
          data-assistant-empty
        >
          <DataViewStatePanel
            state="empty"
            :empty-title="EMPTY_CONVERSATION_TITLE"
            :empty-description="EMPTY_CONVERSATION_HINT"
          >
            <template #empty-media>
              <MessageSquare class="size-icon-lg text-muted-foreground" aria-hidden="true" />
            </template>
          </DataViewStatePanel>
          <div class="grid w-full gap-space-2 sm:grid-cols-3" data-assistant-empty-suggestions>
            <Button
              v-for="suggestion in emptySuggestions"
              :key="suggestion.label"
              type="button"
              variant="outline"
              class="assistant-empty-suggestion h-auto flex-col items-start justify-start gap-space-1 whitespace-normal p-space-3 text-left font-normal"
              :disabled="inputDisabled"
              @click="applyEmptySuggestion(suggestion.text)"
            >
              <span class="inline-flex items-center gap-space-1 text-caption text-muted-foreground" data-assistant-empty-suggestion-label>
                <span
                  v-if="suggestion.write"
                  class="h-space-2 w-space-2 shrink-0 rounded-full bg-brand"
                  aria-hidden="true"
                  data-assistant-suggestion-dot
                ></span>{{ suggestion.label }}
              </span>
              <span class="text-body" data-assistant-empty-suggestion-text>{{ suggestion.text }}</span>
            </Button>
          </div>
        </div>
        <DataViewStatePanel
          v-else-if="firstScreenLoadFailed"
          state="error"
          :error-title="historyError"
          :error-description="loadFailureDescription"
          class="py-space-4"
        >
          <template #error-action>
            <Button type="button" variant="outline" size="sm" class="max-[767px]:min-h-touch-target" :loading="retryingLoad" @click="runLoadFailureAction">{{ loadFailurePolicy?.actionLabel ?? '重试' }}</Button>
            <!-- Nothing else on screen leads out of a deleted address: the top bar renders only with a conversation. -->
            <Button type="button" variant="outline" size="sm" class="max-[767px]:min-h-touch-target" :disabled="submitting" @click="emit('switch-conversation', { kind: 'new' })">新建会话</Button>
            <Button type="button" variant="outline" size="sm" class="max-[767px]:min-h-touch-target" :disabled="submitting" @click="emit('switch-conversation', { kind: 'latest' })">最近会话</Button>
          </template>
        </DataViewStatePanel>
        <template v-for="(entry, index) in visibleEntries" :key="entry.id">
          <div v-if="entry.role === 'user'" data-turn-anchor class="flex justify-end" :class="entrySpacing(index)" :data-assistant-task-id="entry.ownTask?.public_id">
            <div class="grid max-w-[72%] gap-space-2 rounded-lg bg-secondary px-space-3 py-space-2 text-body text-secondary-foreground [overflow-wrap:anywhere] max-[767px]:max-w-[88%]">
              <div
                v-if="entry.explicitAction || (entry.records && entry.records.length > 0)"
                class="flex flex-wrap items-center gap-1.5"
                data-assistant-user-chips
              >
                <span
                  v-if="entry.explicitAction"
                  class="inline-flex max-w-full cursor-default items-center gap-1 rounded-md border border-border bg-card px-2 py-0.5 text-caption leading-snug text-foreground"
                  data-assistant-user-slash-chip
                >
                  <span class="shrink-0 font-semibold text-brand">/</span>
                  <span class="truncate">{{ explicitActionLabel(entry.explicitAction) }}</span>
                </span>
                <template v-for="record in entry.records ?? []" :key="`${record.kind}:${record.id}`">
                  <Tooltip v-if="record.name">
                    <TooltipTrigger as-child>
                      <span
                        class="inline-flex max-w-full cursor-default items-center gap-1 rounded-md border border-border bg-card px-2 py-0.5 text-caption leading-snug text-foreground"
                        data-assistant-user-mention-chip
                      >
                        <span class="shrink-0 font-semibold text-brand">@</span>
                        <span class="max-w-[160px] truncate max-[767px]:max-w-[150px]">{{ record.name }}</span>
                      </span>
                    </TooltipTrigger>
                    <TooltipContent>{{ record.name }}</TooltipContent>
                  </Tooltip>
                  <span
                    v-else
                    class="inline-flex max-w-full cursor-default items-center gap-1 rounded-md border border-border bg-card px-2 py-0.5 text-caption leading-snug text-muted-foreground"
                    data-assistant-user-mention-chip
                    data-assistant-user-mention-degraded
                  >
                    <span class="shrink-0 font-semibold text-muted-foreground">@</span>
                    <span>已关联{{ RECORD_KIND_LABELS[record.kind] }}</span>
                  </span>
                </template>
              </div>
              <div v-if="entry.attachments && entry.attachments.length > 0" class="flex flex-wrap gap-space-2" data-assistant-user-attachments>
                <template v-for="att in entry.attachments" :key="att.file_url">
                  <Tooltip v-if="attachmentPreviewUrls[att.file_url]">
                    <TooltipTrigger as-child>
                      <img
                        :src="attachmentPreviewUrls[att.file_url]"
                        :alt="att.file_name"
                        class="max-h-40 max-w-40 rounded-md border border-border bg-background object-cover"
                        data-assistant-user-attachment-img
                      />
                    </TooltipTrigger>
                    <TooltipContent>{{ att.file_name }}</TooltipContent>
                  </Tooltip>
                  <Tooltip v-else>
                    <TooltipTrigger as-child>
                      <span
                        class="inline-flex max-w-full items-center gap-1.5 rounded-md border border-border bg-background px-space-2 py-space-1 text-caption text-muted-foreground"
                        :data-assistant-user-attachment-expired="att.expired ? '' : undefined"
                        data-assistant-user-attachment-fallback
                      >
                        <span class="max-w-40 truncate">{{ att.file_name }}</span>
                        <span v-if="attachmentStatusText(att) !== ''" class="shrink-0">· {{ attachmentStatusText(att) }}</span>
                      </span>
                    </TooltipTrigger>
                    <TooltipContent>{{ attachmentStatusText(att) === '' ? att.file_name : `${att.file_name} · ${attachmentStatusText(att)}` }}</TooltipContent>
                  </Tooltip>
                </template>
              </div>
              <div v-if="entry.text" class="whitespace-pre-wrap">{{ entry.text }}</div>
            </div>
          </div>
          <div v-else-if="entry.outcome === 'task_completed'" role="separator" aria-label="已处理完成" class="flex items-center gap-space-3" :class="entrySpacing(index)">
            <span aria-hidden="true" class="min-w-0 flex-1 border-t border-border"></span>
            <span class="shrink-0 whitespace-nowrap text-caption text-muted-foreground">已处理完成</span>
            <span aria-hidden="true" class="min-w-0 flex-1 border-t border-border"></span>
          </div>
          <div v-else class="flex items-start gap-space-2" :class="[entrySpacing(index), entry.animateEnter === true ? 'agent-message-enter' : '']" :data-assistant-task-id="entry.ownTask?.public_id">
            <div
              v-if="showsAvatar(index)"
              class="grid h-space-6 w-space-6 shrink-0 place-items-center rounded-full bg-brand text-caption font-semibold leading-none text-brand-foreground select-none"
              aria-hidden="true"
            >AI</div>
            <div v-else class="h-space-6 w-space-6 shrink-0" aria-hidden="true"></div>
            <div class="grid min-w-0 flex-1 gap-space-2">
              <AgentUIMessage
                v-if="entry.ui"
                :message="entry.ui"
                :disabled="busy"
                :locked-action-ids="heldActionIds"
                :notices="interactionNotices"
                :unknown-commit="isEntryUnknownCommit(entry)"
                :reconciling="reconcilePhase === 'checking'"
                @interaction="(actionId, values) => onAssistantInteraction(entry, actionId, values)"
                @action="(actionId) => { onAssistantAction(entry, actionId) }"
                @open-entity="openAssistantEntity"
                @reconcile="manualReconcileCheck"
                @paginate="handlePagination"
                @verify-route="openVerifyRoute"
              />
              <div v-else class="rounded-lg border border-hairline bg-card px-space-3 py-space-2 text-body text-foreground">这条结果暂时无法显示</div>
              <AssistantMessageActions
                v-if="hasMessageActions(entry)"
                :entry="entry"
                :busy="busy"
                @feedback="(rating) => recordFeedback(entry, rating)"
                @reanswer="(actionId) => onAssistantAction(entry, actionId)"
                @edit-reask="editReask(entry)"
                @open-trace="openTrace(entry)"
              />
              <div v-if="(entry.links?.length ?? 0) > 0" class="flex flex-wrap gap-space-2" data-assistant-links>
                <Button
                  v-for="link in entry.links"
                  :key="link.page + (link.customer_public_id ?? '')"
                  type="button"
                  variant="link"
                  size="sm"
                  class="justify-start px-0"
                  @click="openAssistantLink(link)"
                >
                  {{ link.label }}
                </Button>
              </div>
              <Button
                v-if="showExplicitNone(entry)"
                type="button"
                variant="ghost"
                size="sm"
                class="self-start"
                :disabled="busy"
                @click="() => { void gapNone(entry) }"
              >这条没有下一步</Button>
            </div>
          </div>
        </template>
        <div
          v-if="streamingText !== '' && processing.active"
          class="mt-space-4 flex items-start gap-space-2"
          data-assistant-streaming-message
        >
          <div
            class="grid h-space-6 w-space-6 shrink-0 place-items-center rounded-full bg-brand text-caption font-semibold leading-none text-brand-foreground select-none"
            aria-hidden="true"
          >AI</div>
          <div class="min-w-0 flex-1 rounded-lg border border-hairline bg-card px-space-3 py-space-2 text-body text-foreground whitespace-pre-wrap [overflow-wrap:anywhere]">
            <span>{{ streamingText }}</span>
            <span
              class="ml-0.5 inline-block h-4 w-0.5 align-middle bg-foreground animate-pulse motion-reduce:animate-none"
              aria-hidden="true"
            ></span>
          </div>
        </div>
        <div
          v-if="stoppedGeneration !== null && stoppedGeneration.partialText.trim() !== ''"
          class="mt-space-4 flex items-start gap-space-2"
          data-assistant-stopped-partial
        >
          <div
            class="grid h-space-6 w-space-6 shrink-0 place-items-center rounded-full bg-muted text-caption font-semibold leading-none text-muted-foreground select-none"
            aria-hidden="true"
          >AI</div>
          <div class="min-w-0 flex-1 rounded-lg border border-border bg-muted/40 px-space-3 py-space-2 text-body text-foreground whitespace-pre-wrap [overflow-wrap:anywhere]">
            <span>{{ stoppedGeneration.partialText }}</span>
          </div>
        </div>
      </div>
      </div>
      <Transition name="agent-scroll-bottom">
      <Button
        v-if="showScrollToBottom"
        type="button"
        variant="outline"
        size="sm"
        class="absolute bottom-space-3 left-1/2 z-10 -translate-x-1/2 rounded-full shadow-1 max-[767px]:min-h-touch-target"
        aria-label="回到底部"
        data-assistant-scroll-bottom
        @click="scrollToBottomForce(false, true)"
      >
        <ArrowDown aria-hidden="true" />
        <span>{{ hasUnreadBelow ? '有新内容 · 回到底部' : '回到底部' }}</span>
      </Button>
      </Transition>
    </div>

    <div
      class="assistant-transient-stack flex shrink-0 flex-col"
      :class="{ 'assistant-transient-stack--above-pill': showMobileCollapsedPill }"
    >
    <AssistantWaitingHint
      v-if="waitingHint !== null"
      class="mt-space-3 shrink-0"
      :text="waitingHint.text"
      @go="() => { if (waitingHint !== null) void bringTaskIntoView(waitingHint.task_public_id) }"
    />
    <AssistantPendingSummary
      v-if="waitingHint === null && pendingStore !== null && pendingStore.summary !== null"
      class="mt-space-3 shrink-0"
      :summary="pendingStore.summary"
      :disabled="busy"
      @open="openPendingScope"
    />
    <Transition name="agent-process-card">
      <section v-if="liveLoopProcess !== null" class="mt-space-4 grid shrink-0 gap-space-2" aria-label="查了什么" data-assistant-loop-process>
        <AgentUIProcessBlock
          :block="liveLoopProcess"
          :running="canStopLoop"
          :summary="liveLoopProcess.summary ?? null"
        />
        <div v-if="canStopLoop" class="flex items-center justify-end gap-space-2">
          <span class="text-caption text-muted-foreground">正在查，可随时停止</span>
          <Button
            type="button"
            variant="outline"
            size="sm"
            class="max-[767px]:min-h-touch-target"
            data-assistant-loop-stop
            @click="stopLoop"
          >
            <Square class="size-icon-sm" aria-hidden="true" />停止
          </Button>
        </div>
      </section>
    </Transition>

    <Transition name="agent-process-card">
    <section v-if="showProcessCard && liveProcess" class="mt-space-4 grid shrink-0 gap-space-2" aria-label="执行过程">
      <AgentUIProcessBlock
        :block="liveProcess"
        :running="processingInFlight"
        :episode-key="processing.episode"
        :summary="liveProcessSummary"
        :status="processChipStatus"
        :meta="liveStageMetaByKey"
        :step-started-at="activeStepStartedAt"
      />
      <AgentUIBanner
        v-if="processingInFlight"
        tone="info"
        :icon="Info"
        title="原始内容已保存，离开页面也会在后台继续处理"
        role="status"
        aria-live="polite"
      />
    </section>
    </Transition>

    <div
      v-if="canStopGeneration"
      class="mt-space-3 flex shrink-0 flex-wrap items-center justify-between gap-space-2 rounded-lg border border-hairline bg-card px-space-3 py-space-2"
      role="status"
      aria-live="polite"
      data-assistant-streaming-bar
    >
      <span class="text-caption text-muted-foreground">正在整理内容，尚未写入 CRM</span>
      <div class="flex flex-wrap items-center gap-space-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          class="max-[767px]:min-h-touch-target"
          :disabled="stoppingTurn"
          :loading="stoppingTurn"
          data-assistant-stop-generation
          @click="stopGeneration"
        >
          <Square class="size-icon-sm" aria-hidden="true" />停止生成
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          class="max-[767px]:min-h-touch-target"
          :disabled="stoppingTurn"
          data-assistant-cancel-during-stream
          @click="cancelTaskDuringStream"
        >
          <X class="size-icon-sm" aria-hidden="true" />取消
        </Button>
      </div>
    </div>

    <AgentUIBanner
      v-if="stopWriteInProgressNotice !== ''"
      class="mt-space-3 shrink-0"
      tone="warning"
      :icon="Info"
      :title="stopWriteInProgressNotice"
      role="status"
      data-assistant-stop-write-lock
    />

    <AgentUIBanner
      v-if="stoppedGeneration !== null"
      class="mt-space-3 shrink-0"
      tone="neutral"
      :icon="Info"
      title="已停止本次生成"
      role="status"
      data-assistant-stopped-banner
    >
      <p class="m-0 text-caption text-muted-foreground">未写入 CRM，你可以直接补充说明或重新生成。</p>
      <template #actions>
        <Button
          v-if="stoppedGeneration.text.trim() !== ''"
          type="button"
          variant="outline"
          size="sm"
          class="max-[767px]:min-h-touch-target"
          :disabled="busy"
          data-assistant-regenerate
          @click="regenerateStopped"
        >
          <RotateCcw class="size-icon-sm" aria-hidden="true" />重新生成
        </Button>
      </template>
    </AgentUIBanner>

    <nav v-if="visiblePendingDrafts.length > 0" class="mt-space-4 flex shrink-0 flex-wrap items-center gap-space-2" aria-label="待补充" data-assistant-pending-drafts>
      <span class="text-caption text-muted-foreground">待补充</span>
      <Button
        v-for="draft in visiblePendingDrafts"
        :key="draft.public_id"
        type="button"
        variant="outline"
        size="sm"
        class="max-[767px]:min-h-touch-target"
        :disabled="busy || conversation?.pending_choice != null"
        @click="() => { void openPendingDraft(draft) }"
      >
        {{ draft.customer_name ? `${draft.label} · ${draft.customer_name}` : draft.label }}
      </Button>
    </nav>

    <AgentUIBanner
      v-if="reconciliationRequired && reconcilePhase === 'checking'"
      class="mt-space-4 shrink-0"
      tone="info"
      :icon="Info"
      :title="RECONCILE_BANNER_TITLE"
      role="status"
      data-assistant-reconcile="checking"
    >
      <p class="m-0 text-caption text-muted-foreground">{{ RECONCILE_BANNER_BODY }}</p>
    </AgentUIBanner>

    <AgentUIBanner
      v-if="draftRestoredAt !== null"
      class="mt-space-3 shrink-0"
      tone="info"
      :icon="Info"
      :title="`已恢复未发送内容（${draftRestoredAt}）`"
      role="status"
      data-assistant-draft-banner
    >
      <template #actions>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          class="max-[767px]:min-h-touch-target"
          data-assistant-clear-draft
          @click="clearDraft"
        >清空草稿</Button>
      </template>
    </AgentUIBanner>
    </div>

    <input
      ref="fileInputRef"
      type="file"
      accept="image/png,image/jpeg,image/webp"
      multiple
      class="sr-only"
      @change="onFileInputChange"
    />
    <div
      v-if="isMobileComposerExpanded"
      class="assistant-composer-backdrop"
      data-assistant-mobile-backdrop
      aria-hidden="true"
      @click="collapseMobileComposer"
    />
    <!-- 当前带入的记录（画面 26）：独立于胶囊三态，始终贴在收起胶囊上方。 -->
    <div
      v-if="showMobileContext"
      class="assistant-mobile-context"
      data-assistant-mobile-context
    >
      <AssistantContextIndicator :label="contextRecordLabel" @remove="dropContextRecord" />
    </div>
    <div
      v-if="showMobileCollapsedPill && isMobileLockedPill"
      class="assistant-mobile-pill assistant-mobile-pill--locked"
      data-assistant-mobile-composer="locked"
      data-assistant-mobile-lock="reconcile"
    >
      <span class="assistant-mobile-pill__lock-icon" aria-hidden="true">
        <Lock class="size-icon-sm" />
      </span>
      <span
        class="assistant-mobile-pill__status truncate"
        :data-assistant-reconcile-lock="reconciliationRequired ? '' : undefined"
      >{{ mobileLockedLabel }}</span>
      <LoaderCircle
        v-if="reconciliationRequired && reconcilePhase === 'checking'"
        class="size-icon-sm shrink-0 animate-spin text-brand motion-reduce:animate-none"
        role="status"
        :aria-label="RECONCILE_CHECKING_STATUS"
      />
      <Button
        v-else-if="reconciliationRequired && reconcilePhase === 'unconfirmed'"
        type="button"
        variant="outline"
        size="sm"
        class="assistant-mobile-pill__action"
        :disabled="submitting"
        @click="manualReconcileCheck"
      >查看结果</Button>
    </div>
    <div
      v-else-if="showMobileCollapsedPill && isMobileProcessingPill"
      class="assistant-mobile-pill assistant-mobile-pill--processing"
      data-assistant-mobile-composer="locked"
      data-assistant-mobile-lock="processing"
    >
      <LoaderCircle
        v-if="mobilePillSpinning && !showProcessCard"
        class="size-icon-sm shrink-0 animate-spin text-brand motion-reduce:animate-none"
        aria-hidden="true"
      />
      <Info v-else-if="!mobilePillSpinning" class="size-icon-sm shrink-0 text-muted-foreground" aria-hidden="true" />
      <span class="assistant-mobile-pill__status truncate" role="status" aria-live="polite">{{ mobileProcessingLabel }}</span>
      <Button
        v-if="lostSend?.phase === 'unconfirmed'"
        type="button"
        variant="outline"
        size="sm"
        class="assistant-mobile-pill__action"
        :disabled="submitting"
        @click="checkLostSend"
      >查看结果</Button>
      <Button
        v-else-if="showContinuePending"
        type="button"
        variant="outline"
        size="sm"
        class="assistant-mobile-pill__action"
        :disabled="submitting"
        @click="retryPending"
      >继续处理</Button>
      <Button
        v-else-if="!canStopGeneration && !isTerminal && task !== null"
        type="button"
        variant="ghost"
        size="sm"
        class="assistant-mobile-pill__action"
        :disabled="busy || resultPending"
        @click="cancelTask()"
      >算了</Button>
    </div>
    <div
      v-else-if="showMobileCollapsedPill"
      class="assistant-mobile-pill"
      :data-assistant-mobile-composer="mobileComposerState"
    >
      <Tooltip>
        <TooltipTrigger as-child>
          <span class="inline-flex">
            <Button
              type="button"
              variant="ghost"
              size="icon"
              class="assistant-mobile-pill__upload"
              aria-label="上传微信截图/图片"
              :disabled="inputDisabled || pendingAttachments.length >= MAX_ATTACHMENTS"
              data-assistant-mobile-image-upload
              @click="openFilePicker"
            >
              <ImagePlus class="size-icon-sm" aria-hidden="true" />
              <span
                v-if="pendingAttachments.length > 0"
                class="assistant-mobile-pill__badge"
                data-assistant-mobile-attachment-badge
              >{{ pendingAttachments.length }}</span>
            </Button>
          </span>
        </TooltipTrigger>
        <TooltipContent>上传微信截图/图片</TooltipContent>
      </Tooltip>
      <button
        type="button"
        class="assistant-mobile-pill__trigger"
        :class="{ 'is-draft': hasComposerDraft }"
        aria-label="展开输入框"
        data-assistant-mobile-expand
        @click="expandMobileComposer(true)"
      >
        <template v-if="hasComposerDraft">
          <span class="assistant-mobile-pill__draft-tag">[草稿]</span>
          <span class="truncate">{{ mobileDraftSummary }}</span>
        </template>
        <span v-else class="truncate">{{ MOBILE_PILL_PLACEHOLDER }}</span>
      </button>
      <Button
        type="button"
        size="icon"
        class="assistant-mobile-pill__send"
        :class="{ 'is-ready': !sendDisabled }"
        aria-label="发送"
        :disabled="sendDisabled"
        data-assistant-mobile-send
        @click="submitText"
      >
        <ArrowUp class="size-icon-sm" aria-hidden="true" />
      </Button>
    </div>
    <Popover v-else :open="mentionOpen || slashOpen" @update:open="handleComposerPopoverOpenChange">
      <PopoverAnchor as-child>
        <div
          data-assistant-composer
          class="assistant-composer relative mt-space-4 shrink-0 rounded-lg border border-input bg-card p-space-3 transition-colors hover:border-ring-input focus-within:border-ring-input"
          :class="{
            'assistant-composer--mobile-sheet': isMobileComposerExpanded,
            'assistant-composer--keyboard-open': isMobileComposerExpanded && mobileKeyboardInset > 0,
          }"
          :style="isMobileComposerExpanded ? { '--mobile-keyboard-inset': `${mobileKeyboardInset}px` } : undefined"
          :data-assistant-mobile-composer="mobileComposerState ?? undefined"
        >
      <div
        v-if="isMobileComposerExpanded"
        class="assistant-composer__sheet-header mb-space-1 flex items-center justify-between gap-space-2"
        data-assistant-mobile-sheet-header
      >
        <div class="flex min-w-0 items-center gap-space-2">
          <Badge v-if="activityBadge" variant="secondary">{{ activityBadge }}</Badge>
          <span v-else-if="pendingAttachments.length > 0" class="text-caption text-muted-foreground">
            已选 {{ pendingAttachments.length }}/{{ MAX_ATTACHMENTS }} 张图片
          </span>
        </div>
        <Tooltip>
          <TooltipTrigger as-child>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              class="max-[767px]:min-h-touch-target max-[767px]:min-w-touch-target"
              aria-label="收起输入框"
              data-assistant-mobile-collapse
              @click="collapseMobileComposer"
            >
              <ChevronDown class="size-icon-sm" aria-hidden="true" />
            </Button>
          </TooltipTrigger>
          <TooltipContent>收起输入框</TooltipContent>
        </Tooltip>
      </div>
      <p v-if="reconciliationRequired" class="mb-space-2 flex items-center gap-space-2 text-caption text-muted-foreground" data-assistant-reconcile-lock>
        <LoaderCircle v-if="reconcilePhase === 'checking'" class="size-icon-sm shrink-0 animate-spin text-brand motion-reduce:animate-none" aria-hidden="true" />
        <Lock v-else class="size-icon-sm shrink-0" aria-hidden="true" />
        <span>{{ RECONCILE_LOCKED_HINT }}</span>
      </p>
      <div v-if="lostSend?.phase === 'checking'" class="mb-space-2 flex items-center gap-space-2 text-caption font-medium text-brand" role="status" data-assistant-lost-send="checking">
        <LoaderCircle class="size-icon-sm animate-spin motion-reduce:animate-none" aria-hidden="true" />
        <span>保存中…</span>
      </div>
      <div v-else-if="autoResumingPending && !processing.active && !recoveryNotice" class="mb-space-2 flex items-center gap-space-2 text-caption font-medium text-brand" role="status">
        <LoaderCircle class="size-icon-sm animate-spin motion-reduce:animate-none" aria-hidden="true" />
        <span>正在恢复上一条请求…</span>
      </div>
      <div v-else-if="routing || recoveryNotice || (processing.active && !(showProcessCard && liveProcess))" class="mb-space-2 flex items-center gap-space-2 text-caption font-medium text-brand" role="status" aria-live="polite">
        <LoaderCircle v-if="routing || processing.active || autoRecovering" class="size-icon-sm animate-spin motion-reduce:animate-none" aria-hidden="true" />
        <span>{{ routing ? '正在处理…' : (recoveryNotice || processingHint) }}</span>
      </div>
      <p v-if="reconciliationRequired && reconcilePhase === 'unconfirmed'" class="mb-space-2 flex items-center gap-space-2 text-caption text-muted-foreground" role="status" data-assistant-reconcile="unconfirmed">
        <Info class="size-icon-sm shrink-0" aria-hidden="true" />
        <span>{{ UNCONFIRMED_MESSAGE }}</span>
      </p>
      <p v-else-if="lostSendNotice" class="mb-space-2 flex items-center gap-space-2 text-caption text-muted-foreground" role="status" :data-assistant-lost-send="lostSend?.phase">
        <Info class="size-icon-sm shrink-0" aria-hidden="true" />
        <span>{{ lostSendNotice }}</span>
      </p>
      <p v-else-if="reconcileNotWrittenNotice" class="mb-space-2 flex items-center gap-space-2 text-caption text-muted-foreground" role="status" data-assistant-reconcile="not_written">
        <Info class="size-icon-sm shrink-0" aria-hidden="true" />
        <span>{{ reconcileNotWrittenNotice }}</span>
      </p>
      <p v-else-if="showContinuePending" class="mb-space-2 flex items-center gap-space-2 text-caption text-muted-foreground" role="status" data-assistant-pending-resume="failed">
        <Info class="size-icon-sm shrink-0" aria-hidden="true" />
        <span>{{ PENDING_RESUME_FALLBACK_NOTICE }}</span>
      </p>
      <p v-if="attachmentError !== ''" class="mb-space-2 text-caption text-tone-danger" role="alert" data-assistant-attachment-error>
        {{ attachmentError }}
      </p>
      <AssistantQuickQuestions
        v-if="quickQuestions.length > 0"
        class="mb-space-2"
        :items="quickQuestions"
        :disabled="inputDisabled"
        @pick="pickQuickQuestion"
      />
      <div
        v-if="selectedAction !== null || mentionedRecords.length > 0 || pendingAttachments.length > 0"
        class="mb-space-2 flex flex-wrap items-center gap-space-2"
        data-assistant-composer-chips
      >
        <span
          v-if="selectedAction !== null"
          class="inline-flex max-w-full items-center gap-space-1 rounded-md border border-border bg-secondary px-space-2 py-space-1 text-caption text-secondary-foreground"
          data-assistant-slash-chip
        >
          <Tooltip>
            <TooltipTrigger as-child>
              <span class="max-w-[160px] truncate">/ {{ selectedAction.label }}</span>
            </TooltipTrigger>
            <TooltipContent>{{ selectedAction.label }}</TooltipContent>
          </Tooltip>
          <button
            type="button"
            class="inline-flex shrink-0 items-center justify-center rounded-sm text-muted-foreground hover:text-foreground max-[767px]:min-h-touch-target max-[767px]:min-w-touch-target"
            aria-label="移除操作"
            @click="removeSelectedAction"
          >
            <X class="size-icon-sm" aria-hidden="true" />
          </button>
        </span>
        <span
          v-for="record in mentionedRecords"
          :key="record.kind"
          class="inline-flex max-w-full items-center gap-space-1 rounded-md border border-border bg-secondary px-space-2 py-space-1 text-caption text-secondary-foreground"
          data-assistant-mention-chip
        >
          <Tooltip>
            <TooltipTrigger as-child>
              <span class="max-w-[160px] truncate">@ {{ record.name }}</span>
            </TooltipTrigger>
            <TooltipContent>{{ record.name }}</TooltipContent>
          </Tooltip>
          <button
            type="button"
            class="inline-flex shrink-0 items-center justify-center rounded-sm text-muted-foreground hover:text-foreground max-[767px]:min-h-touch-target max-[767px]:min-w-touch-target"
            :aria-label="`移除关联${RECORD_KIND_LABELS[record.kind]}`"
            @click="removeMentionedRecord(record.kind)"
          >
            <X class="size-icon-sm" aria-hidden="true" />
          </button>
        </span>
        <span
          v-for="att in pendingAttachments"
          :key="att.id"
          class="inline-flex max-w-full items-center gap-space-1 rounded-md border border-border bg-muted px-space-2 py-space-1 text-caption text-foreground"
          data-assistant-attachment-chip
        >
          <span class="shrink-0 rounded-sm bg-secondary px-1 text-caption font-semibold text-secondary-foreground">图片</span>
          <Tooltip>
            <TooltipTrigger as-child>
              <span class="max-w-[160px] truncate">{{ att.file_name }}</span>
            </TooltipTrigger>
            <TooltipContent>{{ att.file_name }}</TooltipContent>
          </Tooltip>
          <span class="shrink-0 text-muted-foreground">{{ formatFileSize(att.size_bytes) }}</span>
          <button
            type="button"
            class="inline-flex shrink-0 items-center justify-center rounded-sm text-muted-foreground hover:text-foreground max-[767px]:min-h-touch-target max-[767px]:min-w-touch-target"
            :aria-label="`移除附件 ${att.file_name}`"
            @click="removeAttachment(att.id)"
          >
            <X class="size-icon-sm" aria-hidden="true" />
          </button>
        </span>
      </div>
      <Textarea
        ref="composerRef"
        aria-label="客户沟通内容"
        v-model="inputText"
        :rows="2"
        :disabled="inputDisabled"
        :placeholder="inputPlaceholder"
        class="assistant-composer__textarea resize-none border-0 p-0 shadow-none focus-visible:ring-0 max-[767px]:p-0 max-[767px]:text-base max-[767px]:leading-6"
        @keydown="onComposerKeydown"
        @paste="onComposerPaste"
      />
      <div class="assistant-composer__actions mt-space-2 flex flex-wrap items-center justify-between gap-space-2">
        <div class="assistant-composer__tools flex flex-wrap items-center gap-space-1">
          <AssistantContextIndicator
            v-if="contextRecordLabel !== ''"
            class="mr-space-1"
            :label="contextRecordLabel"
            @remove="dropContextRecord"
          />
          <Tooltip>
            <TooltipTrigger as-child>
              <span class="inline-flex">
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  class="max-[767px]:min-h-touch-target max-[767px]:min-w-touch-target"
                  aria-label="@ 指定客户、商机或合同"
                  :disabled="inputDisabled"
                  data-assistant-mention-trigger
                  @click="openMentionPopover"
                >
                  <AtSign class="size-icon-sm" aria-hidden="true" />
                </Button>
              </span>
            </TooltipTrigger>
            <TooltipContent>@ 指定客户、商机或合同</TooltipContent>
          </Tooltip>
          <Tooltip>
            <TooltipTrigger as-child>
              <span class="inline-flex">
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  class="max-[767px]:min-h-touch-target max-[767px]:min-w-touch-target"
                  aria-label="/ 指定操作"
                  :disabled="inputDisabled"
                  data-assistant-slash-trigger
                  @click="openSlashPopover"
                >
                  <Slash class="size-icon-sm" aria-hidden="true" />
                </Button>
              </span>
            </TooltipTrigger>
            <TooltipContent>/ 操作与我的问法</TooltipContent>
          </Tooltip>
          <Tooltip>
            <TooltipTrigger as-child>
              <span class="inline-flex">
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  class="max-[767px]:min-h-touch-target max-[767px]:min-w-touch-target"
                  aria-label="上传微信截图/图片"
                  :disabled="inputDisabled || pendingAttachments.length >= MAX_ATTACHMENTS"
                  data-assistant-image-upload
                  @click="openFilePicker"
                >
                  <ImagePlus class="size-icon-sm" aria-hidden="true" />
                </Button>
              </span>
            </TooltipTrigger>
            <TooltipContent>上传微信截图/图片</TooltipContent>
          </Tooltip>
          <Badge v-if="activityBadge" variant="secondary" class="hidden sm:inline-flex">{{ activityBadge }}</Badge>
        </div>
        <div class="flex flex-wrap items-center gap-space-2">
          <p v-if="showReprocess" class="m-0 text-caption text-muted-foreground">重新处理不会重复写入。</p>
          <Button v-if="showReprocess" variant="outline" class="max-[767px]:min-h-touch-target" :disabled="submitting" @click="reprocessTurn">重新处理</Button>
          <Button v-if="reconciliationRequired && reconcilePhase === 'unconfirmed'" variant="outline" class="max-[767px]:min-h-touch-target" :disabled="submitting" @click="manualReconcileCheck">核对写入结果</Button>
          <Button v-else-if="lostSend?.phase === 'unconfirmed'" variant="outline" class="max-[767px]:min-h-touch-target" :disabled="submitting" @click="checkLostSend">核对写入结果</Button>
          <Button v-if="showContinuePending" variant="outline" class="max-[767px]:min-h-touch-target" :disabled="submitting" @click="retryPending">继续处理</Button>
          <Button v-if="!canStopGeneration && ((!isTerminal && task !== null) || conversation?.pending_choice != null)" variant="ghost" class="max-[767px]:min-h-touch-target" :disabled="busy || resultPending" @click="cancelTask()">
            <X aria-hidden="true" />算了
          </Button>
          <Tooltip>
            <TooltipTrigger as-child>
              <span class="inline-flex" :tabindex="sendDisabled ? 0 : undefined">
                <Button aria-label="发送" :size="isMobileViewport ? 'default' : 'icon'" class="max-[767px]:min-h-touch-target" :loading="sendingText" :disabled="sendDisabled" @click="submitText">
                  <ArrowUp aria-hidden="true" /><template v-if="isMobileViewport">发送</template>
                </Button>
              </span>
            </TooltipTrigger>
            <TooltipContent>发送（Enter · Shift+Enter 换行）</TooltipContent>
          </Tooltip>
        </div>
      </div>
        </div>
      </PopoverAnchor>
      <PopoverContent
        side="top"
        align="start"
        :side-offset="8"
        class="w-[var(--reka-popper-anchor-width)] p-space-2"
        @open-auto-focus.prevent
        @close-auto-focus.prevent
        @interact-outside="handleComposerPopoverInteractOutside"
      >
        <div
          v-if="mentionOpen"
          role="listbox"
          aria-label="选择关联记录"
          data-assistant-mention-popover
        >
          <div class="mb-space-1 px-space-2 text-caption text-muted-foreground">
            选择客户、商机或合同 · 输入关键词筛选（↑↓ 选择，Enter 确认）
          </div>
          <div v-if="mentionLoading && mentionResults.length === 0" class="grid gap-space-1 px-space-2 py-space-1" role="status" aria-busy="true" aria-label="正在搜索">
            <span class="sr-only">正在搜索…</span>
            <Skeleton class="h-control" />
            <Skeleton class="h-control" />
          </div>
          <div v-else-if="mentionResults.length === 0" class="px-space-2 py-space-2 text-caption text-muted-foreground">没有找到匹配的记录</div>
          <div v-else class="m-0 grid max-h-64 gap-space-1 overflow-y-auto p-0">
            <template v-for="group in mentionGroups" :key="group.kind">
              <div class="px-space-2 pt-space-1 text-caption text-muted-foreground" aria-hidden="true">{{ group.label }}</div>
              <ul class="m-0 grid list-none gap-space-1 p-0" :aria-label="group.label">
                <li v-for="item in group.items" :key="`${item.kind}:${item.id}`">
                  <button
                    type="button"
                    role="option"
                    :aria-selected="mentionResults.indexOf(item) === mentionActiveIndex"
                    class="flex w-full items-center justify-between rounded-md px-space-2 py-space-2 text-left text-body transition-colors max-[767px]:min-h-touch-target"
                    :class="mentionResults.indexOf(item) === mentionActiveIndex ? 'bg-accent text-accent-foreground' : 'text-foreground hover:bg-wash-hover'"
                    @mousedown.prevent="selectMentionRecord(item)"
                    @mouseenter="mentionActiveIndex = mentionResults.indexOf(item)"
                  >
                    <span class="truncate">{{ item.name }}</span>
                  </button>
                </li>
              </ul>
            </template>
          </div>
        </div>
        <div
          v-else-if="slashOpen"
          role="listbox"
          aria-label="操作与我的问法"
          data-assistant-slash-popover
        >
          <div class="mb-space-1 px-space-2 text-caption text-muted-foreground">
            输入关键词筛选（↑↓ 选择，Enter 确认）
          </div>
          <div class="px-space-2 pb-space-1 text-caption text-muted-foreground" aria-hidden="true">操作</div>
          <div v-if="capabilitiesLoading && capabilities === null" class="grid gap-space-1 px-space-2 py-space-1" role="status" aria-busy="true" aria-label="正在加载快捷操作">
            <span class="sr-only">正在加载快捷操作…</span>
            <Skeleton class="h-control" />
            <Skeleton class="h-control" />
          </div>
          <div v-else-if="filteredSlashActions.length === 0" class="px-space-2 py-space-2 text-caption text-muted-foreground" data-assistant-slash-empty>{{ slashEmptyText }}</div>
          <ul v-else class="m-0 grid max-h-56 list-none gap-space-1 overflow-y-auto p-0">
            <li v-for="(action, idx) in filteredSlashActions" :key="action.kind">
              <button
                type="button"
                role="option"
                :aria-selected="idx === slashActiveIndex"
                :data-assistant-slash-option="action.kind"
                class="flex w-full items-center justify-between gap-space-2 rounded-md px-space-2 py-space-2 text-left text-body transition-colors max-[767px]:min-h-touch-target"
                :class="idx === slashActiveIndex ? 'bg-accent text-accent-foreground' : 'text-foreground hover:bg-wash-hover'"
                @mousedown.prevent="selectSlashAction(action)"
                @mouseenter="slashActiveIndex = idx"
              >
                <span class="shrink-0 font-medium">/ {{ action.label }}</span>
                <span class="min-w-0 truncate text-caption text-muted-foreground">{{ action.description }}</span>
                <span v-if="action.abbr" class="shrink-0 font-mono text-caption text-muted-foreground" data-assistant-slash-abbr>{{ action.abbr }}</span>
              </button>
            </li>
          </ul>
          <div role="group" aria-label="我的问法">
            <div class="mt-space-2 border-t border-hairline px-space-2 pt-space-2 text-caption text-muted-foreground" aria-hidden="true">我的问法</div>
            <div v-if="savedQuestionsLoading" class="grid gap-space-1 px-space-2 py-space-1" role="status" aria-busy="true" aria-label="正在加载我的问法">
              <span class="sr-only">正在加载…</span>
              <Skeleton class="h-control" />
              <Skeleton class="h-control" />
            </div>
            <div v-else-if="savedQuestionsFailed" class="flex items-center gap-space-2 px-space-2 py-space-1 text-caption text-tone-danger" role="alert" data-assistant-saved-error>
              <span>问法加载失败</span>
              <Button type="button" variant="ghost" size="sm" class="max-[767px]:min-h-touch-target" @click="loadSavedQuestions">重试</Button>
            </div>
            <div v-else-if="filteredSavedQuestions.length === 0" class="px-space-2 py-space-1 text-caption text-muted-foreground" data-assistant-saved-empty>
              还没有问法
            </div>
            <ul v-else class="m-0 grid max-h-40 list-none gap-space-1 overflow-y-auto p-0">
              <li v-for="question in filteredSavedQuestions" :key="question.public_id" class="flex items-center gap-space-1">
                <!-- 按下时不把焦点从输入框抢走；动作交给 click，键盘 Enter / 空格同样可用。 -->
                <button
                  type="button"
                  class="min-w-0 flex-1 rounded-md px-space-2 py-space-2 text-left text-body text-foreground hover:bg-wash-hover max-[767px]:min-h-touch-target"
                  data-assistant-saved-question
                  @mousedown.prevent
                  @click="useSavedQuestion(question)"
                >
                  <span class="block truncate font-medium">{{ question.title }}</span>
                  <span class="block truncate text-caption text-muted-foreground">{{ question.content }}</span>
                </button>
                <button
                  type="button"
                  class="inline-flex shrink-0 items-center justify-center rounded-sm text-muted-foreground hover:text-foreground max-[767px]:min-h-touch-target max-[767px]:min-w-touch-target"
                  :aria-label="`删除问法 ${question.title}`"
                  @mousedown.prevent
                  @click="deleteSavedQuestion(question)"
                >
                  <X class="size-icon-sm" aria-hidden="true" />
                </button>
              </li>
            </ul>
            <button
              type="button"
              class="mt-space-2 flex w-full items-center gap-space-1 rounded-md px-space-2 py-space-2 text-left text-body text-foreground hover:bg-wash-hover max-[767px]:min-h-touch-target"
              data-assistant-save-question
              @mousedown.prevent
              @click="openSaveQuestion"
            >
              <Plus class="size-icon-sm" aria-hidden="true" />把这次提问存为问法
            </button>
          </div>
        </div>
      </PopoverContent>
    </Popover>
    <SavedQuestionsDialog v-model:open="saveQuestionOpen" :initial-content="lastAskedText" @saved="onQuestionSaved" />
    <AssistantTurnTraceSheet
      v-model:open="traceOpen"
      :entry-id="traceTarget?.entryId ?? null"
      :conversation-id="traceTarget?.conversationId ?? ''"
    />
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

@keyframes agent-message-enter {
  from {
    opacity: 0;
    transform: translateY(6px);
  }

  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.agent-message-enter {
  animation: agent-message-enter var(--duration-overlay) var(--ease-standard) both;
}

.agent-process-card-enter-active {
  transition:
    opacity var(--duration-overlay) var(--ease-standard),
    transform var(--duration-overlay) var(--ease-standard);
}

.agent-process-card-leave-active {
  transition:
    opacity var(--duration-base) var(--ease-standard),
    transform var(--duration-base) var(--ease-standard);
}

.agent-process-card-enter-from,
.agent-process-card-leave-to {
  opacity: 0;
  transform: translateY(6px);
}

.agent-scroll-bottom-enter-active,
.agent-scroll-bottom-leave-active {
  transition:
    opacity var(--duration-base) var(--ease-standard),
    transform var(--duration-base) var(--ease-standard);
}

.agent-scroll-bottom-enter-from,
.agent-scroll-bottom-leave-to {
  opacity: 0;
  transform: translate(-50%, 6px);
}

@media (max-width: $bp-sm - 1) {
  .assistant-empty-suggestion {
    min-height: var(--touch-target);
    padding: $space-2 $space-3;
    border: none;
    border-radius: var(--mobile-card-radius);
    background: hsl(var(--card));
    box-shadow: var(--mobile-card-shadow);
  }

  .assistant-message-list {
    padding-bottom: calc(var(--mobile-dock-height) + var(--safe-bottom) + 52px + $space-4 + $space-4 + var(--assistant-context-band, 0px));
  }

  // 当前带入的记录悬在收起胶囊上方一行：消息区与输入区上方的常驻条都让出这一行。
  .assistant-root--mobile-context {
    --assistant-context-band: calc(var(--touch-target) + #{$space-2});
  }

  [data-assistant-scroll-bottom] {
    bottom: calc(var(--mobile-dock-height) + var(--safe-bottom) + 52px + $space-4 + $space-3 + var(--assistant-context-band, 0px));
  }

  .assistant-transient-stack--above-pill:not(:empty) {
    margin-bottom: calc(var(--mobile-dock-height) + var(--safe-bottom) + 52px + $space-4 + $space-2 + var(--assistant-context-band, 0px));
  }
  .assistant-composer-backdrop {
    position: fixed;
    inset: 0;
    z-index: calc(var(--z-sheet) - 1);
    background: var(--scrim-sheet);
    backdrop-filter: blur(4px);
    -webkit-backdrop-filter: blur(4px);
  }

  .assistant-mobile-pill {
    position: fixed;
    left: $space-3;
    right: $space-3;
    bottom: calc(var(--mobile-dock-height) + var(--safe-bottom) + $space-4);
    z-index: calc(var(--z-mobile-dock) - 1);
    display: flex;
    align-items: center;
    gap: $space-1;
    height: calc(var(--touch-target) + 2 * $space-1);
    min-height: calc(var(--touch-target) + 2 * $space-1);
    margin-top: 0;
    padding: $space-1;
    border-radius: 999px;
    border: 1px solid var(--mobile-dock-border);
    background: var(--mobile-dock-bg);
    box-shadow: var(--mobile-dock-shadow);
    backdrop-filter: blur(18px);
    -webkit-backdrop-filter: blur(18px);
    flex-shrink: 0;
  }

  // 当前带入的记录（画面 26）：贴在收起胶囊上方一行，点 × 本次不带。
  .assistant-mobile-context {
    position: fixed;
    left: $space-3;
    right: $space-3;
    bottom: calc(var(--mobile-dock-height) + var(--safe-bottom) + $space-4 + var(--touch-target) + 2 * $space-1 + $space-2);
    z-index: calc(var(--z-mobile-dock) - 1);
    display: flex;
    justify-content: flex-start;
    pointer-events: none;

    > * {
      pointer-events: auto;
    }
  }

  .assistant-mobile-pill--locked {
    padding: $space-1 $space-3;
    gap: $space-2;
    background: hsl(var(--muted) / 0.88);
    color: hsl(var(--muted-foreground));
  }

  .assistant-mobile-pill--processing {
    padding: $space-1 $space-2 $space-1 $space-3;
    gap: $space-2;
  }

  .assistant-mobile-pill__lock-icon {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
    color: hsl(var(--muted-foreground));
  }

  .assistant-mobile-pill__status {
    flex: 1;
    min-width: 0;
    font-size: var(--font-size-body);
    line-height: 20px;
    color: hsl(var(--muted-foreground));
  }

  .assistant-mobile-pill--processing .assistant-mobile-pill__status {
    color: hsl(var(--foreground));
    font-weight: 500;
  }

  .assistant-mobile-pill__action {
    flex-shrink: 0;
    min-height: var(--touch-target);
  }

  .assistant-mobile-pill__upload {
    position: relative;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
    width: var(--touch-target);
    height: var(--touch-target);
    min-width: var(--touch-target);
    min-height: var(--touch-target);
    border: none;
    border-radius: 999px;
    background: transparent;
    color: hsl(var(--brand));
    transition: background-color var(--duration-base) var(--ease-standard);
    -webkit-tap-highlight-color: transparent;

    &:active:not(:disabled) {
      background: hsl(var(--muted));
    }

    &:disabled {
      opacity: var(--disabled-opacity);
    }
  }

  .assistant-mobile-pill__badge {
    position: absolute;
    top: 4px;
    right: 4px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 16px;
    height: 16px;
    padding: 0 4px;
    border-radius: 999px;
    background: hsl(var(--brand));
    color: hsl(var(--brand-foreground));
    font-size: var(--font-size-caption);
    font-weight: 600;
    line-height: 1;
  }

  .assistant-mobile-pill__trigger {
    display: flex;
    align-items: center;
    gap: $space-1;
    flex: 1;
    min-width: 0;
    min-height: var(--touch-target);
    padding: 0 $space-1;
    border: none;
    background: transparent;
    text-align: left;
    font-size: var(--font-size-body);
    line-height: 20px;
    color: hsl(var(--muted-foreground));
    -webkit-tap-highlight-color: transparent;

    &.is-draft {
      color: hsl(var(--foreground));
    }
  }

  .assistant-mobile-pill__draft-tag {
    flex-shrink: 0;
    font-size: var(--font-size-caption);
    font-weight: 600;
    color: hsl(var(--brand));
  }

  .assistant-mobile-pill__send {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
    width: var(--touch-target);
    height: var(--touch-target);
    min-width: var(--touch-target);
    min-height: var(--touch-target);
    border: none;
    border-radius: 999px;
    background: hsl(var(--muted));
    color: hsl(var(--muted-foreground));
    transition: background-color var(--duration-base) var(--ease-standard),
      color var(--duration-base) var(--ease-standard);
    -webkit-tap-highlight-color: transparent;

    &.is-ready {
      background: hsl(var(--primary));
      color: hsl(var(--primary-foreground));
    }

    &:disabled {
      opacity: 1;
      cursor: default;
    }
  }

  .assistant-composer {
    margin-top: $space-2;
    padding: $space-2 $space-3;
    border: none;
    border-radius: var(--mobile-card-radius);
    background: hsl(var(--card));
    box-shadow: var(--mobile-card-shadow);
  }

  .assistant-composer--mobile-sheet {
    position: fixed;
    left: 0;
    right: 0;
    bottom: 0;
    transform: translateY(calc(-1 * var(--mobile-keyboard-inset, 0px)));
    z-index: var(--z-sheet);
    margin-top: 0;
    padding: $space-2 $space-3 calc($space-3 + var(--safe-bottom));
    border: none;
    border-top: 1.5px solid hsl(var(--ring-input));
    border-radius: var(--radius-xl) var(--radius-xl) 0 0;
    background: hsl(var(--card));
    box-shadow: var(--shadow-2);
    transition: transform var(--duration-base) var(--ease-standard);
  }

  .assistant-composer__textarea {
    min-height: 72px;
  }

  .assistant-composer--mobile-sheet.assistant-composer--keyboard-open {
    padding-bottom: $space-3;
  }

  .assistant-composer__actions {
    min-width: 0;
    gap: $space-1 $space-2;
  }

  .assistant-composer__tools {
    min-width: 0;
    gap: 2px;
  }
}
</style>
