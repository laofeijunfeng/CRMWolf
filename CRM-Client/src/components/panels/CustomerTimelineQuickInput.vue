<script setup lang="ts">
/**
 * 客户动态统一单输入框（CRM-332，对齐设计稿 1 与设计稿 4）。
 *
 * - 默认收起为单行入口条，右侧直达「对外跟进 / 仅内部讨论 / + 建待办」，不抢首屏动态流。
 * - 展开「对外跟进」支持：
 *   1) 中性跟进方式胶囊（无评分门槛）
 *   2) 正文内联 @同事 提醒与一键加协作成员
 *   3) 可选「顺手派一条待办」并按业务类型智能推荐执行人与条件授权
 *   4) 透明智能旅程预选（自动推荐 / 改选进行中旅程 / 不关联旅程仅客户级）
 * - 展开「仅内部讨论」复用 DiscussionComposer（仅内部 · 不计触达）。
 * - 展开「只建待办」支持中性业务类型、执行人推荐与条件协作成员授权。
 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { getActivePinia } from 'pinia'
import {
  AtSign,
  CalendarClock,
  ChevronDown,
  Loader2,
  PenLine,
} from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { DatePicker } from '@/components/ui/date-picker'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { FOLLOW_UP_METHOD_OPTIONS } from '@/components/dialogs/followUpForm'
import customerActivityApi, {
  type CustomerActivityAttachedTodoCreate,
  type CustomerActivityCreate,
} from '@/api/customerActivity'
import dealJourneyApi, {
  type CustomerDealJourneyRecommendationResponse,
} from '@/api/dealJourney'
import {
  followUpTaskApi,
  type FollowUpTaskBusinessType,
  type FollowUpTaskLinkedEntityType,
  type TodoAssigneeCandidate,
  type TodoAssigneeCandidatesResponse,
} from '@/api/followUpTask'
import {
  internalDiscussionApi,
  type AttachableTargetItem,
  type DiscussionEntityType,
  type MentionCandidateItem,
  type MentionCandidatesResponse,
} from '@/api/internalDiscussion'
import DiscussionComposer from '@/components/discussions/DiscussionComposer.vue'
import {
  avatarInitialForName,
  avatarToneForUser,
  detectMentionTrigger,
  type ActiveMentionTrigger,
  type DiscussionComposerExpose,
  type DiscussionComposerSubmitPayload,
} from '@/components/discussions/discussionFormat'
import AssigneePicker from '@/components/todo/AssigneePicker.vue'
import {
  combineDueDateAndTime,
  defaultCollaborationDueParts,
  formatShortDueDateLabel,
  getMemberRoleForBusinessType,
  TODO_BUSINESS_TYPE_OPTIONS,
  TODO_TIME_SLOT_OPTIONS,
} from '@/components/todo/todoUtils'
import type { DealJourney } from '@/schemas/dealJourney'
import { useUserStore } from '@/stores/user'
import { useFollowUpConfirmationStore } from '@/stores/followUpConfirmation'
import { confirmDiscardChanges } from '@/utils/confirmDialog'
import { handleApiError } from '@/utils/errorHandler'
import { logger } from '@/utils/logger'

import type { QuickInputMode } from '@/utils/customerTimeline'
type JourneyChoiceMode = 'auto' | 'explicit' | 'customer_only'

type QuickJourneyOption = Pick<DealJourney, 'public_id' | 'name'> & { status?: string }

interface RecommendedJourneyHint {
  publicId: string | null
  name: string | null
  reason: string | null
}

const props = withDefaults(defineProps<{
  customerId: string
  customerName?: string
  journeys?: QuickJourneyOption[]
  recommendedJourney?: RecommendedJourneyHint | null
  lockedJourneyId?: string | null
  lockedJourneyName?: string
  canCreateActivity?: boolean
  canManageCustomerMembers?: boolean
  defaultExpanded?: boolean
  initialMode?: QuickInputMode
}>(), {
  customerName: '',
  journeys: () => [],
  recommendedJourney: null,
  lockedJourneyId: null,
  lockedJourneyName: '',
  canCreateActivity: true,
  canManageCustomerMembers: false,
  defaultExpanded: false,
  initialMode: 'activity',
})

const emit = defineEmits<{
  success: []
  'discussion-created': []
  'todo-created': []
  'collaborators-granted': [userIds: number[]]
  'dirty-change': [dirty: boolean]
  collapsed: []
}>()

const hasPinia = getActivePinia() !== undefined
const userStore = hasPinia ? useUserStore() : null
const confirmationStore = hasPinia ? useFollowUpConfirmationStore() : null

const currentUserIdStr = computed(() =>
  userStore?.userInfo?.id !== undefined ? String(userStore.userInfo.id) : '',
)

const isJourneyLocked = computed(
  () => props.lockedJourneyId !== null && props.lockedJourneyId !== undefined && props.lockedJourneyId !== '',
)

const expanded = ref(props.defaultExpanded)
const activeMode = ref<QuickInputMode>(
  props.initialMode === 'activity' && !props.canCreateActivity ? 'discussion' : props.initialMode,
)

watch(
  () => props.canCreateActivity,
  (allowed) => {
    if (!allowed && activeMode.value === 'activity') {
      activeMode.value = 'discussion'
    }
  },
)

const modeOptions = computed<{ value: QuickInputMode; label: string }[]>(() => [
  ...(props.canCreateActivity ? [{ value: 'activity' as const, label: '对外跟进' }] : []),
  { value: 'discussion', label: '仅内部讨论' },
  { value: 'todo', label: '只建待办' },
])

// ==================== 透明智能旅程推荐 ====================
const fetchedRecommendation = ref<CustomerDealJourneyRecommendationResponse | null>(null)
let recommendationLoadedFor = ''

async function ensureJourneyRecommendation(): Promise<void> {
  if (isJourneyLocked.value || !props.customerId || recommendationLoadedFor === props.customerId) return
  recommendationLoadedFor = props.customerId
  try {
    fetchedRecommendation.value = await dealJourneyApi.getRecommendedByCustomer(props.customerId)
  } catch {
    // 推荐接口失败时平稳降级为 props.recommendedJourney 与 props.journeys
  }
}

const activeJourneys = computed<QuickJourneyOption[]>(() => {
  const fromApi = fetchedRecommendation.value?.active_journeys ?? []
  if (fromApi.length > 0) return fromApi
  return props.journeys.filter(
    (j) => j.status === undefined || j.status === 'ACTIVE' || j.status === 'WON',
  )
})

const recommendedJourneyId = computed<string | null>(() => {
  const fromProp = props.recommendedJourney?.publicId ?? null
  if (fromProp !== null && fromProp !== '') return fromProp
  const fromApi = fetchedRecommendation.value?.recommended_journey_public_id ?? null
  if (fromApi !== null && fromApi !== '') return fromApi
  if (activeJourneys.value.length === 1) return activeJourneys.value[0]?.public_id ?? null
  return null
})

const recommendedJourneyName = computed<string>(() => {
  const fromProp = props.recommendedJourney?.name ?? null
  if (fromProp !== null && fromProp !== '') return fromProp
  const fromApi = fetchedRecommendation.value?.recommended_journey_name ?? null
  if (fromApi !== null && fromApi !== '') return fromApi
  if (recommendedJourneyId.value !== null) {
    const matched = activeJourneys.value.find((j) => j.public_id === recommendedJourneyId.value)
    if (matched !== undefined) return matched.name
  }
  return ''
})

const journeyChoiceMode = ref<JourneyChoiceMode>('auto')
const explicitJourneyId = ref<string | null>(null)

const effectiveJourneyBinding = computed<{
  mode: JourneyChoiceMode
  publicId: string | null
  label: string
}>(() => {
  if (isJourneyLocked.value && props.lockedJourneyId !== null && props.lockedJourneyId !== '') {
    return {
      mode: 'explicit',
      publicId: props.lockedJourneyId,
      label: props.lockedJourneyName || '本业务旅程',
    }
  }
  if (journeyChoiceMode.value === 'customer_only') {
    return { mode: 'customer_only', publicId: null, label: '不关联旅程（仅客户级）' }
  }
  if (journeyChoiceMode.value === 'explicit' && explicitJourneyId.value !== null) {
    const matched = activeJourneys.value.find((j) => j.public_id === explicitJourneyId.value)
      ?? props.journeys.find((j) => j.public_id === explicitJourneyId.value)
    return {
      mode: 'explicit',
      publicId: explicitJourneyId.value,
      label: matched?.name ?? '已选业务旅程',
    }
  }
  if (recommendedJourneyId.value !== null) {
    return {
      mode: 'auto',
      publicId: recommendedJourneyId.value,
      label: `${recommendedJourneyName.value || '进行中旅程'} · 自动推荐`,
    }
  }
  return { mode: 'customer_only', publicId: null, label: '不关联旅程（仅客户级）' }
})

function selectAutoJourney(): void {
  journeyChoiceMode.value = 'auto'
  explicitJourneyId.value = null
}

function selectExplicitJourney(publicId: string): void {
  journeyChoiceMode.value = 'explicit'
  explicitJourneyId.value = publicId
}

function selectCustomerOnlyJourney(): void {
  journeyChoiceMode.value = 'customer_only'
  explicitJourneyId.value = null
}

// ==================== 1. 对外跟进状态 + 内联 @同事 + 顺手派待办 ====================
const PRIMARY_METHODS: Record<string, string> = {
  PHONE_FOLLOW_UP: '电话',
  WECHAT_FOLLOW_UP: '微信',
  ONLINE_MEETING: '线上会议',
  VISIT_FOLLOW_UP: '线下拜访',
}
const PRIMARY_METHOD_ORDER = ['PHONE_FOLLOW_UP', 'WECHAT_FOLLOW_UP', 'ONLINE_MEETING', 'VISIT_FOLLOW_UP']
const primaryMethodOptions = PRIMARY_METHOD_ORDER.map((value) => ({
  value,
  label: PRIMARY_METHODS[value] ?? value,
}))
const moreMethodOptions = FOLLOW_UP_METHOD_OPTIONS.filter(
  (option) => PRIMARY_METHODS[option.value] === undefined,
)

const activityTextareaRef = ref<HTMLTextAreaElement | null>(null)
const activityMethod = ref('PHONE_FOLLOW_UP')
const activityContent = ref('')
const activityContentError = ref('')
const submittingActivity = ref(false)

const selectedMoreMethod = computed(() =>
  moreMethodOptions.find((option) => option.value === activityMethod.value),
)

// 内联 @同事 候选状态
const mentionOpen = ref(false)
const mentionTrigger = ref<ActiveMentionTrigger | null>(null)
const mentionLoading = ref(false)
const mentionResponse = ref<MentionCandidatesResponse | null>(null)
const mentionActiveIndex = ref(0)
const pickedMentions = ref<Map<number, MentionCandidateItem>>(new Map())
const grantMentionCollaborators = ref(true)
let mentionDebounceTimer: number | undefined
let mentionAbortController: AbortController | null = null

const flatMentionCandidates = computed<MentionCandidateItem[]>(() => {
  const resp = mentionResponse.value
  if (!resp) return []
  return [...resp.customer_team, ...resp.authorized_team, ...resp.unauthorized_team]
})

const activeMentionedCandidates = computed<MentionCandidateItem[]>(() => {
  const result: MentionCandidateItem[] = []
  for (const candidate of pickedMentions.value.values()) {
    if (activityContent.value.includes(`@${candidate.name}`)) {
      result.push(candidate)
    }
  }
  return result
})

const unauthorizedMentionedCandidates = computed<MentionCandidateItem[]>(() => {
  if (!(mentionResponse.value?.can_grant_collaborator ?? props.canManageCustomerMembers)) return []
  return activeMentionedCandidates.value.filter(
    (c) => !c.has_entity_access && c.can_be_granted_collaborator,
  )
})

const unauthorizedMentionNames = computed(() =>
  unauthorizedMentionedCandidates.value.map((c) => c.name).join('、'),
)

async function loadMentionCandidates(query: string): Promise<void> {
  if (!props.customerId) return
  if (mentionAbortController) mentionAbortController.abort()
  mentionAbortController = new AbortController()
  mentionLoading.value = true
  try {
    const resp = await internalDiscussionApi.listMentionCandidates({
      entityType: 'CUSTOMER',
      entityId: props.customerId,
      q: query,
      signal: mentionAbortController.signal,
    })
    mentionResponse.value = resp
    mentionActiveIndex.value = 0
  } catch (err: unknown) {
    if (err instanceof Error && err.name === 'CanceledError') return
    if (err instanceof DOMException && err.name === 'AbortError') return
  } finally {
    mentionLoading.value = false
  }
}

function scheduleMentionFetch(query: string): void {
  if (mentionDebounceTimer !== undefined) window.clearTimeout(mentionDebounceTimer)
  mentionDebounceTimer = window.setTimeout(() => {
    void loadMentionCandidates(query)
  }, 140)
}

function closeMentionPopover(): void {
  mentionOpen.value = false
  mentionTrigger.value = null
}

function handleActivityInput(): void {
  activityContentError.value = ''
  const el = activityTextareaRef.value
  if (!el) return
  const trigger = detectMentionTrigger(activityContent.value, el.selectionStart ?? activityContent.value.length)
  if (!trigger) {
    closeMentionPopover()
    return
  }
  mentionTrigger.value = trigger
  mentionOpen.value = true
  scheduleMentionFetch(trigger.query)
}

function handleInsertAtTrigger(): void {
  const el = activityTextareaRef.value
  if (!el) return
  const pos = el.selectionStart ?? activityContent.value.length
  const before = activityContent.value.slice(0, pos)
  const after = activityContent.value.slice(pos)
  const needsSpace = before.length > 0 && !/\s$/.test(before)
  const inserted = needsSpace ? ' @' : '@'
  activityContent.value = `${before}${inserted}${after}`
  const nextPos = before.length + inserted.length
  void nextTick(() => {
    el.focus()
    el.setSelectionRange(nextPos, nextPos)
    mentionTrigger.value = { startIndex: nextPos - 1, endIndex: nextPos, query: '' }
    mentionOpen.value = true
    void loadMentionCandidates('')
  })
}

function selectMentionCandidate(candidate: MentionCandidateItem): void {
  const trigger = mentionTrigger.value
  const el = activityTextareaRef.value
  if (!trigger) return
  const before = activityContent.value.slice(0, trigger.startIndex)
  const after = activityContent.value.slice(trigger.endIndex)
  const token = `@${candidate.name} `
  activityContent.value = `${before}${token}${after}`
  const nextMap = new Map(pickedMentions.value)
  nextMap.set(candidate.user_id, candidate)
  pickedMentions.value = nextMap
  closeMentionPopover()
  const nextPos = before.length + token.length
  void nextTick(() => {
    el?.focus()
    el?.setSelectionRange(nextPos, nextPos)
  })
}

function handleActivityKeydown(event: KeyboardEvent): void {
  if (mentionOpen.value && flatMentionCandidates.value.length > 0) {
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      mentionActiveIndex.value = (mentionActiveIndex.value + 1) % flatMentionCandidates.value.length
      return
    }
    if (event.key === 'ArrowUp') {
      event.preventDefault()
      mentionActiveIndex.value = (mentionActiveIndex.value - 1 + flatMentionCandidates.value.length) % flatMentionCandidates.value.length
      return
    }
    if (event.key === 'Enter' || event.key === 'Tab') {
      const picked = flatMentionCandidates.value[mentionActiveIndex.value]
      if (picked) {
        event.preventDefault()
        selectMentionCandidate(picked)
        return
      }
    }
    if (event.key === 'Escape') {
      event.preventDefault()
      closeMentionPopover()
      return
    }
  }
  if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
    event.preventDefault()
    void handleActivitySubmit()
  }
}

// 顺手派一条待办状态
const attachTodoEnabled = ref(false)
const attachTodoBusinessType = ref<FollowUpTaskBusinessType>('CUSTOMER_FOLLOW_UP')
function toBusinessType(value: unknown): FollowUpTaskBusinessType {
  if (typeof value === 'string') {
    const found = TODO_BUSINESS_TYPE_OPTIONS.find((item) => item.value === value)
    if (found !== undefined) return found.value
  }
  return 'CUSTOMER_FOLLOW_UP'
}
const attachTodoTitle = ref('')
const attachTodoAssigneeId = ref(currentUserIdStr.value)
const attachInitialDue = defaultCollaborationDueParts()
const attachTodoDueDate = ref<Date | null>(attachInitialDue.date)
const attachTodoDueTimeSlot = ref(attachInitialDue.timeSlot)
const attachTodoDatePopoverOpen = ref(false)
const attachTodoCandidatesMeta = ref<TodoAssigneeCandidatesResponse | null>(null)
const attachTodoSelectedCandidate = ref<TodoAssigneeCandidate | null>(null)
const attachTodoGrantCollaborator = ref(true)

const attachTodoDueSummary = computed(() =>
  formatShortDueDateLabel(attachTodoDueDate.value, attachTodoDueTimeSlot.value),
)
const attachTodoRoleInfo = computed(() => getMemberRoleForBusinessType(attachTodoBusinessType.value))

const canGrantAttachTodoCollaborator = computed(() => {
  const candidate = attachTodoSelectedCandidate.value
  if (candidate === null) return false
  const canManage = props.canManageCustomerMembers
    || (attachTodoCandidatesMeta.value?.can_manage_customer_members ?? false)
    || candidate.can_grant_collaborator
  if (!canManage) return false
  const alreadyAuthorized = candidate.is_owner || candidate.is_customer_collaborator
  return !candidate.can_view_entity || !alreadyAuthorized
})

function handleAttachTodoCandidateLoaded(resp: TodoAssigneeCandidatesResponse): void {
  attachTodoCandidatesMeta.value = resp
  if (attachTodoAssigneeId.value !== '') {
    const all = [...resp.recommended, ...resp.authorized, ...resp.masked]
    const matched = all.find((c) => c.id === attachTodoAssigneeId.value) ?? null
    if (matched !== null) {
      attachTodoSelectedCandidate.value = matched
    }
  }
}

function handleAttachTodoCandidateSelected(candidate: TodoAssigneeCandidate | null): void {
  attachTodoSelectedCandidate.value = candidate
  attachTodoGrantCollaborator.value = candidate !== null && !candidate.can_view_entity
}

const isActivityDirty = computed(
  () => activityContent.value.trim().length > 0 || (attachTodoEnabled.value && attachTodoTitle.value.trim().length > 0),
)

function resetActivityForm(): void {
  activityMethod.value = 'PHONE_FOLLOW_UP'
  activityContent.value = ''
  activityContentError.value = ''
  pickedMentions.value = new Map()
  grantMentionCollaborators.value = true
  closeMentionPopover()
  attachTodoEnabled.value = false
  attachTodoBusinessType.value = 'CUSTOMER_FOLLOW_UP'
  attachTodoTitle.value = ''
  attachTodoAssigneeId.value = currentUserIdStr.value
  const due = defaultCollaborationDueParts()
  attachTodoDueDate.value = due.date
  attachTodoDueTimeSlot.value = due.timeSlot
  attachTodoDatePopoverOpen.value = false
  attachTodoSelectedCandidate.value = null
  attachTodoGrantCollaborator.value = true
  journeyChoiceMode.value = 'auto'
  explicitJourneyId.value = null
}

async function handleActivitySubmit(): Promise<void> {
  if (submittingActivity.value) return
  const cleanContent = activityContent.value.trim()
  if (cleanContent === '') {
    activityContentError.value = '请输入跟进内容'
    activityTextareaRef.value?.focus()
    return
  }

  let attachedTodoPayload: CustomerActivityAttachedTodoCreate | null = null
  if (attachTodoEnabled.value) {
    const cleanTodoTitle = attachTodoTitle.value.trim()
    if (cleanTodoTitle === '') {
      toast.warning('请填写顺手派发的待办内容，或取消勾选顺手派待办')
      return
    }
    if (attachTodoDueDate.value === null) {
      toast.warning('请选择待办截止时间')
      return
    }
    const shouldGrant = canGrantAttachTodoCollaborator.value && attachTodoGrantCollaborator.value
    const resolvedRole = attachTodoSelectedCandidate.value?.recommended_member_role ?? attachTodoRoleInfo.value.role
    attachedTodoPayload = {
      title: cleanTodoTitle,
      business_type: attachTodoBusinessType.value,
      assignee_id: attachTodoAssigneeId.value !== '' ? attachTodoAssigneeId.value : (currentUserIdStr.value || null),
      due_at: combineDueDateAndTime(attachTodoDueDate.value, attachTodoDueTimeSlot.value),
      ...(shouldGrant ? { grant_collaborator: true, member_role: resolvedRole } : {}),
    }
  }

  const binding = effectiveJourneyBinding.value
  const mentionedUserIds = activeMentionedCandidates.value.map((c) => c.user_id)
  const grantMentionIds = grantMentionCollaborators.value
    ? unauthorizedMentionedCandidates.value.map((c) => c.user_id)
    : []

  const payload: CustomerActivityCreate = {
    activity_kind: activityMethod.value,
    source_content: cleanContent,
    deal_journey_binding_mode: binding.mode,
    deal_journey_public_id: binding.publicId,
    ...(mentionedUserIds.length > 0 ? { mentioned_user_ids: mentionedUserIds } : {}),
    ...(grantMentionIds.length > 0 ? { grant_collaborator_user_ids: grantMentionIds } : {}),
    ...(attachedTodoPayload !== null ? { attached_todo: attachedTodoPayload } : {}),
  }

  submittingActivity.value = true
  try {
    const resp = await customerActivityApi.createActivity(props.customerId, payload)
    const grantedIds = resp.granted_collaborator_user_ids ?? []
    if (grantedIds.length > 0) {
      emit('collaborators-granted', grantedIds)
    }
    const hasAttached = attachedTodoPayload !== null || (resp.created_todo_public_id !== null && resp.created_todo_public_id !== undefined)
    toast.success(hasAttached ? '跟进已保存，并已联动派发待办' : '跟进已保存')
    resetActivityForm()
    expanded.value = false
    if (confirmationStore) void confirmationStore.fetchUrgentSummary().catch(() => undefined)
    emit('success')
    if (hasAttached) emit('todo-created')
    emit('collapsed')
  } catch (error: unknown) {
    handleApiError(error, '保存客户跟进失败')
  } finally {
    submittingActivity.value = false
  }
}

// ==================== 2. 仅内部讨论状态 ====================
const discussionComposerRef = ref<DiscussionComposerExpose | null>(null)
const submittingDiscussion = ref(false)
const discussionDirty = ref(false)

const discussionEntityType = computed<DiscussionEntityType>(() =>
  isJourneyLocked.value ? 'DEAL_JOURNEY' : 'CUSTOMER',
)
const discussionEntityId = computed(() =>
  isJourneyLocked.value ? props.lockedJourneyId ?? '' : props.customerId,
)

const discussionAttachableTargets = computed<AttachableTargetItem[]>(() => {
  if (isJourneyLocked.value || props.journeys.length === 0) return []
  return [
    {
      entity_type: 'CUSTOMER',
      entity_id: props.customerId,
      label: `本客户${props.customerName ? `（${props.customerName}）` : ''}`,
      short_label: '本客户',
    },
    ...props.journeys.map((journey) => ({
      entity_type: 'DEAL_JOURNEY' as const,
      entity_id: journey.public_id,
      label: `${journey.name}（旅程）`,
      short_label: journey.name,
    })),
  ]
})

async function handleDiscussionSubmit(payload: DiscussionComposerSubmitPayload): Promise<void> {
  if (submittingDiscussion.value) return
  submittingDiscussion.value = true
  try {
    const resp = await internalDiscussionApi.create({
      entity_type: payload.entityType,
      entity_id: payload.entityId,
      content: payload.content,
      mentioned_user_ids: payload.mentionedUserIds,
      grant_collaborator_user_ids: payload.grantCollaboratorUserIds,
    })
    discussionComposerRef.value?.reset()
    discussionDirty.value = false
    expanded.value = false
    if (confirmationStore) void confirmationStore.fetchUrgentSummary().catch(() => undefined)
    if (resp.granted_collaborator_user_ids.length > 0) {
      emit('collaborators-granted', resp.granted_collaborator_user_ids)
      toast.success('内部讨论已发送，并已同步添加为客户协作成员')
    } else {
      toast.success('内部讨论已发送')
    }
    emit('discussion-created')
    emit('collapsed')
  } catch (err: unknown) {
    logger.warn('[CustomerTimelineQuickInput]', '发送内部讨论失败', { error: err })
    toast.error('发送失败，请重试')
  } finally {
    submittingDiscussion.value = false
  }
}

// ==================== 3. 只建待办状态 ====================
const CUSTOMER_TODO_TARGET = 'customer'
const todoInputRef = ref<HTMLInputElement | null>(null)
const todoBusinessType = ref<FollowUpTaskBusinessType>('CUSTOMER_FOLLOW_UP')
const todoTitle = ref('')
const todoTargetValue = ref(CUSTOMER_TODO_TARGET)
const todoAssigneeId = ref(currentUserIdStr.value)
const initialDue = defaultCollaborationDueParts()
const todoDueDate = ref<Date | null>(initialDue.date)
const todoDueTimeSlot = ref(initialDue.timeSlot)
const todoDatePopoverOpen = ref(false)
const submittingTodo = ref(false)
const todoCandidatesMeta = ref<TodoAssigneeCandidatesResponse | null>(null)
const todoSelectedCandidate = ref<TodoAssigneeCandidate | null>(null)
const todoGrantCollaborator = ref(true)

const todoDueSummary = computed(() => formatShortDueDateLabel(todoDueDate.value, todoDueTimeSlot.value))
const todoRoleInfo = computed(() => getMemberRoleForBusinessType(todoBusinessType.value))

const todoTarget = computed<{ entityType: FollowUpTaskLinkedEntityType; entityId: string }>(() => {
  if (isJourneyLocked.value && props.lockedJourneyId !== null && props.lockedJourneyId !== '') {
    return { entityType: 'DEAL_JOURNEY', entityId: props.lockedJourneyId }
  }
  if (todoTargetValue.value !== CUSTOMER_TODO_TARGET && todoTargetValue.value !== '') {
    return { entityType: 'DEAL_JOURNEY', entityId: todoTargetValue.value }
  }
  return { entityType: 'CUSTOMER', entityId: props.customerId }
})

const canGrantTodoCollaborator = computed(() => {
  const candidate = todoSelectedCandidate.value
  if (candidate === null) return false
  const canManage = props.canManageCustomerMembers
    || (todoCandidatesMeta.value?.can_manage_customer_members ?? false)
    || candidate.can_grant_collaborator
  if (!canManage) return false
  const alreadyAuthorized = candidate.is_owner || candidate.is_customer_collaborator
  return !candidate.can_view_entity || !alreadyAuthorized
})

function handleTodoCandidateLoaded(resp: TodoAssigneeCandidatesResponse): void {
  todoCandidatesMeta.value = resp
  if (todoAssigneeId.value !== '') {
    const all = [...resp.recommended, ...resp.authorized, ...resp.masked]
    const matched = all.find((c) => c.id === todoAssigneeId.value) ?? null
    if (matched !== null) {
      todoSelectedCandidate.value = matched
    }
  }
}

function handleTodoCandidateSelected(candidate: TodoAssigneeCandidate | null): void {
  todoSelectedCandidate.value = candidate
  todoGrantCollaborator.value = candidate !== null && !candidate.can_view_entity
}

const isTodoDirty = computed(() => todoTitle.value.trim().length > 0)

function resetTodoForm(): void {
  todoBusinessType.value = 'CUSTOMER_FOLLOW_UP'
  todoTitle.value = ''
  todoTargetValue.value = CUSTOMER_TODO_TARGET
  todoAssigneeId.value = currentUserIdStr.value
  const dueParts = defaultCollaborationDueParts()
  todoDueDate.value = dueParts.date
  todoDueTimeSlot.value = dueParts.timeSlot
  todoDatePopoverOpen.value = false
  todoSelectedCandidate.value = null
  todoGrantCollaborator.value = true
}

async function handleTodoSubmit(): Promise<void> {
  const cleanTitle = todoTitle.value.trim()
  if (!cleanTitle) {
    toast.warning('请填写待办内容')
    return
  }
  if (!todoDueDate.value) {
    toast.warning('请选择截止时间')
    return
  }
  const assignee = todoAssigneeId.value || currentUserIdStr.value
  if (!assignee) {
    toast.warning('请选择执行人')
    return
  }
  const shouldGrant = canGrantTodoCollaborator.value && todoGrantCollaborator.value
  const resolvedRole = todoSelectedCandidate.value?.recommended_member_role ?? todoRoleInfo.value.role
  submittingTodo.value = true
  try {
    const target = todoTarget.value
    await followUpTaskApi.createCollaborationTodo({
      title: cleanTitle,
      business_type: todoBusinessType.value,
      due_at: combineDueDateAndTime(todoDueDate.value, todoDueTimeSlot.value),
      assignee_id: assignee,
      linked_entity_type: target.entityType,
      linked_entity_id: target.entityId,
      ...(shouldGrant ? { grant_collaborator: true, member_role: resolvedRole } : {}),
    })
    const isSelf = currentUserIdStr.value !== '' && currentUserIdStr.value === assignee
    toast.success(isSelf ? '待办已创建' : '待办已派发，将通过飞书通知同事')
    resetTodoForm()
    expanded.value = false
    if (confirmationStore) void confirmationStore.fetchUrgentSummary().catch(() => undefined)
    emit('todo-created')
    emit('collapsed')
  } catch (error: unknown) {
    handleApiError(error, '创建待办失败')
  } finally {
    submittingTodo.value = false
  }
}

// ==================== 展开/收起与脏状态 ====================
const isDirty = computed(() => isActivityDirty.value || discussionDirty.value || isTodoDirty.value)

watch(isDirty, (dirty) => emit('dirty-change', dirty), { flush: 'sync' })
onBeforeUnmount(() => {
  if (mentionDebounceTimer !== undefined) window.clearTimeout(mentionDebounceTimer)
  if (mentionAbortController) mentionAbortController.abort()
  if (isDirty.value) emit('dirty-change', false)
})

function resetAll(): void {
  resetActivityForm()
  discussionComposerRef.value?.reset()
  discussionDirty.value = false
  resetTodoForm()
  expanded.value = props.defaultExpanded
  activeMode.value = props.canCreateActivity ? 'activity' : 'discussion'
  recommendationLoadedFor = ''
  fetchedRecommendation.value = null
}

watch(() => [props.customerId, props.lockedJourneyId], resetAll)

async function collapse(): Promise<void> {
  if (submittingActivity.value || submittingDiscussion.value || submittingTodo.value) return
  if (isDirty.value && !(await confirmDiscardChanges('close'))) return
  resetActivityForm()
  discussionComposerRef.value?.reset()
  discussionDirty.value = false
  resetTodoForm()
  expanded.value = false
  emit('collapsed')
}

async function expand(methodOrMode?: string): Promise<void> {
  expanded.value = true
  void ensureJourneyRecommendation()
  if (methodOrMode === 'discussion' || methodOrMode === 'todo') {
    activeMode.value = methodOrMode
    await nextTick()
    if (methodOrMode === 'discussion') discussionComposerRef.value?.focus()
    else todoInputRef.value?.focus()
    return
  }
  if (props.canCreateActivity) {
    activeMode.value = 'activity'
    if (methodOrMode !== undefined && methodOrMode !== 'activity') {
      activityMethod.value = methodOrMode
    }
    await nextTick()
    activityTextareaRef.value?.focus()
  } else {
    activeMode.value = 'discussion'
    await nextTick()
    discussionComposerRef.value?.focus()
  }
}

defineExpose({ expand, collapse })
</script>

<template>
  <div
    class="rounded-xl border border-hairline bg-card transition-shadow max-md:rounded-[var(--mobile-card-radius)] max-md:border-0 max-md:shadow-1"
    data-testid="timeline-quick-input"
  >
    <!-- 默认收起态：单行轻入口 -->
    <div
      v-if="!expanded"
      role="button"
      tabindex="0"
      class="flex min-h-12 w-full cursor-text items-center justify-between gap-2 px-3.5 py-2 transition-colors hover:bg-muted/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      data-testid="timeline-quick-collapsed-bar"
      @click="expand(canCreateActivity ? 'activity' : 'discussion')"
      @keydown.enter.prevent="expand(canCreateActivity ? 'activity' : 'discussion')"
    >
      <div class="flex min-w-0 flex-1 items-center gap-2 text-body text-muted-foreground">
        <PenLine class="size-icon-sm shrink-0 text-muted-foreground" aria-hidden="true" />
        <span class="truncate">记录客户跟进、输入 @ 内部讨论，或顺手派一条待办...</span>
      </div>

      <div class="flex shrink-0 items-center gap-1.5">
        <button
          v-if="canCreateActivity"
          type="button"
          class="inline-flex h-control-sm cursor-pointer items-center rounded-full border-0 bg-foreground px-3 text-caption font-medium text-background transition-opacity hover:opacity-90"
          data-testid="timeline-quick-collapsed-activity"
          @click.stop="expand('activity')"
        >
          对外跟进
        </button>
        <button
          type="button"
          class="inline-flex h-control-sm cursor-pointer items-center rounded-full border border-hairline bg-muted/70 px-3 text-caption font-medium text-foreground transition-colors hover:bg-muted"
          data-testid="timeline-quick-collapsed-discussion"
          @click.stop="expand('discussion')"
        >
          仅内部讨论
        </button>
        <button
          type="button"
          class="inline-flex h-control-sm cursor-pointer items-center rounded-full border border-hairline bg-muted/70 px-3 text-caption font-medium text-foreground transition-colors hover:bg-muted"
          data-testid="timeline-quick-collapsed-todo"
          @click.stop="expand('todo')"
        >
          + 建待办
        </button>
      </div>
    </div>

    <!-- 展开态：单输入框三模式切换 -->
    <div v-else class="flex flex-col gap-3 p-3.5" data-testid="timeline-quick-expanded">
      <!-- 顶部模式切换 + 右侧语义提示 -->
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div
          class="inline-flex items-center gap-0.5 rounded-full bg-[var(--surface-segmented)] p-0.5"
          role="tablist"
          aria-label="输入模式"
          data-testid="timeline-quick-mode-tabs"
        >
          <button
            v-for="option in modeOptions"
            :key="option.value"
            type="button"
            role="tab"
            :aria-selected="activeMode === option.value"
            class="inline-flex h-control-sm cursor-pointer items-center rounded-full border border-transparent bg-transparent px-3 text-caption font-medium text-muted-foreground transition-colors hover:text-foreground max-md:h-control-lg"
            :class="activeMode === option.value ? 'border-hairline bg-card font-semibold text-foreground shadow-1' : ''"
            :data-testid="`timeline-quick-mode-${option.value}`"
            @click="activeMode = option.value"
          >
            {{ option.label }}
          </button>
        </div>

        <span
          v-if="activeMode === 'activity'"
          class="rounded-full bg-muted px-2.5 py-0.5 text-caption font-medium text-muted-foreground"
          data-testid="timeline-quick-activity-hint"
        >
          对外 · 刷新触达
        </span>
        <span
          v-else-if="activeMode === 'discussion'"
          class="rounded-full bg-muted px-2.5 py-0.5 text-caption font-medium text-muted-foreground"
          data-testid="timeline-quick-discussion-hint"
        >
          仅内部 · 不计触达
        </span>
        <span
          v-else
          class="rounded-full bg-muted px-2.5 py-0.5 text-caption font-medium text-muted-foreground"
          data-testid="timeline-quick-todo-hint"
        >
          同步待办中心
        </span>
      </div>

      <!-- 模式 1：对外跟进 -->
      <form
        v-if="activeMode === 'activity' && canCreateActivity"
        class="flex flex-col gap-3"
        aria-label="记录对外跟进"
        data-testid="timeline-quick-activity-form"
        @submit.prevent="handleActivitySubmit"
      >
        <!-- 跟进方式中性胶囊 -->
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex flex-wrap items-center gap-1.5" role="group" aria-label="跟进方式">
            <button
              v-for="option in primaryMethodOptions"
              :key="option.value"
              type="button"
              class="inline-flex h-control-sm cursor-pointer items-center rounded-full border px-3 text-caption font-medium transition-colors max-md:h-control-lg"
              :class="activityMethod === option.value
                ? 'border-foreground bg-foreground text-background'
                : 'border-hairline bg-muted/60 text-foreground hover:bg-muted'"
              :aria-pressed="activityMethod === option.value"
              :data-testid="`timeline-quick-input-method-${option.value}`"
              @click="activityMethod = option.value"
            >
              {{ option.label }}
            </button>

            <DropdownMenu>
              <DropdownMenuTrigger as-child>
                <button
                  type="button"
                  class="inline-flex h-control-sm cursor-pointer items-center gap-1 rounded-full border px-3 text-caption font-medium transition-colors max-md:h-control-lg"
                  :class="selectedMoreMethod !== undefined
                    ? 'border-foreground bg-foreground text-background'
                    : 'border-hairline bg-muted/60 text-foreground hover:bg-muted'"
                  data-testid="timeline-quick-input-more"
                >
                  <span>{{ selectedMoreMethod?.label ?? '更多' }}</span>
                  <ChevronDown class="size-3" aria-hidden="true" />
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start">
                <DropdownMenuItem
                  v-for="option in moreMethodOptions"
                  :key="option.value"
                  :data-testid="`timeline-quick-input-method-${option.value}`"
                  @select="activityMethod = option.value"
                >
                  {{ option.label }}
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>

          <button
            type="button"
            class="inline-flex h-control-sm cursor-pointer items-center gap-1 rounded-full border border-hairline bg-card px-2.5 text-caption text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
            data-testid="timeline-quick-activity-at-btn"
            @click="handleInsertAtTrigger"
          >
            <AtSign class="size-3" aria-hidden="true" />
            <span>提醒同事</span>
          </button>
        </div>

        <!-- 正文输入 + 内联 @同事 弹层 -->
        <div class="relative">
          <textarea
            ref="activityTextareaRef"
            v-model="activityContent"
            rows="3"
            placeholder="记录沟通事实或粘贴会议纪要，敲 @ 可提醒同事协同..."
            class="w-full resize-y rounded-xl border border-border bg-card px-3 py-2.5 text-body leading-relaxed text-foreground outline-none transition-colors placeholder:text-muted-foreground focus:border-foreground/50 max-md:text-body-strong"
            :disabled="submittingActivity"
            data-testid="timeline-quick-activity-textarea"
            @input="handleActivityInput"
            @keydown="handleActivityKeydown"
          />

          <p
            v-if="activityContentError !== ''"
            class="mt-1 mb-0 text-caption font-medium text-tone-danger"
            role="alert"
          >
            {{ activityContentError }}
          </p>

          <!-- @同事候选下拉 -->
          <div
            v-if="mentionOpen"
            class="absolute left-0 right-0 z-30 mt-1 max-h-56 overflow-y-auto rounded-xl border border-hairline bg-popover p-1.5 shadow-lg"
            data-testid="timeline-quick-mention-popover"
          >
            <div v-if="mentionLoading" class="flex items-center gap-2 px-2.5 py-2 text-caption text-muted-foreground">
              <Loader2 class="size-3.5 animate-spin" aria-hidden="true" />
              <span>正在匹配同事…</span>
            </div>
            <div v-else-if="flatMentionCandidates.length === 0" class="px-2.5 py-2 text-caption text-muted-foreground">
              没有匹配的同事
            </div>
            <button
              v-for="(candidate, idx) in flatMentionCandidates"
              :key="candidate.user_id"
              type="button"
              class="flex w-full cursor-pointer items-center justify-between gap-2 rounded-lg border-0 bg-transparent px-2.5 py-1.5 text-left text-body transition-colors hover:bg-muted"
              :class="idx === mentionActiveIndex ? 'bg-muted' : ''"
              @mousedown.prevent="selectMentionCandidate(candidate)"
            >
              <span class="flex min-w-0 items-center gap-2">
                <span
                  class="tone-surface inline-flex size-5 shrink-0 items-center justify-center rounded-full text-caption font-semibold"
                  :data-tone="avatarToneForUser(candidate.user_id)"
                >
                  {{ avatarInitialForName(candidate.name) }}
                </span>
                <span class="truncate font-medium text-foreground">{{ candidate.name }}</span>
                <span v-if="candidate.role_subtitle" class="truncate text-caption text-muted-foreground">
                  {{ candidate.role_subtitle }}
                </span>
              </span>
              <span class="shrink-0 rounded bg-muted px-1.5 py-0.5 text-caption text-muted-foreground">
                {{ candidate.access_label }}
              </span>
            </button>
          </div>
        </div>

        <!-- 若正文中 @ 了无权限同事，允许一步授予协作成员 -->
        <label
          v-if="unauthorizedMentionedCandidates.length > 0"
          class="flex cursor-pointer items-center gap-2 rounded-lg bg-muted/50 px-3 py-2 text-caption text-foreground"
        >
          <Checkbox
            :checked="grantMentionCollaborators"
            @update:checked="grantMentionCollaborators = $event === true"
          />
          <span>同时加 {{ unauthorizedMentionNames }} 为客户协作成员（可查看本客户跟进）</span>
        </label>

        <!-- 可选：顺手派一条待办 -->
        <div class="rounded-xl border border-hairline bg-muted/40 p-3">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <label class="flex cursor-pointer items-center gap-2 text-body font-medium text-foreground">
              <Checkbox
                :checked="attachTodoEnabled"
                data-testid="timeline-quick-attach-todo-toggle"
                @update:checked="attachTodoEnabled = $event === true"
              />
              <span>顺手派一条待办（下一步可选指派他人）</span>
            </label>
            <span class="text-caption text-muted-foreground">同步待办中心</span>
          </div>

          <div v-if="attachTodoEnabled" class="mt-2.5 flex flex-col gap-2" data-testid="timeline-quick-attach-todo-fields">
            <div class="flex flex-col gap-2 sm:flex-row">
              <Select
                :model-value="attachTodoBusinessType"
                @update:model-value="attachTodoBusinessType = toBusinessType($event)"
              >
                <SelectTrigger
                  class="h-control-sm w-full bg-card text-caption sm:w-32"
                  aria-label="待办业务类型"
                  data-testid="timeline-quick-attach-todo-type"
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem
                    v-for="option in TODO_BUSINESS_TYPE_OPTIONS"
                    :key="option.value"
                    :value="option.value"
                  >
                    {{ option.label }}
                  </SelectItem>
                </SelectContent>
              </Select>

              <input
                v-model="attachTodoTitle"
                type="text"
                placeholder="输入待办标题，如：联系 IT 确认私有化部署排期…"
                class="h-control-sm min-w-0 flex-1 rounded-lg border border-border bg-card px-2.5 text-body text-foreground outline-none focus:border-foreground/50 max-md:h-touch-target max-md:text-body-strong"
                :disabled="submittingActivity"
                data-testid="timeline-quick-attach-todo-title"
              />
            </div>

            <div class="flex flex-wrap items-center gap-2">
              <AssigneePicker
                v-model="attachTodoAssigneeId"
                entity-type="CUSTOMER"
                :entity-id="customerId"
                :business-type="attachTodoBusinessType"
                compact
                prefix-label="执行人："
                @loaded="handleAttachTodoCandidateLoaded"
                @select-candidate="handleAttachTodoCandidateSelected"
              />

              <Popover v-model:open="attachTodoDatePopoverOpen">
                <PopoverTrigger as-child>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    class="h-control-sm gap-1.5 bg-card px-2.5 text-caption font-normal tabular-nums max-md:min-h-touch-target"
                    data-testid="timeline-quick-attach-todo-due"
                  >
                    <CalendarClock class="size-icon-xs text-muted-foreground" aria-hidden="true" />
                    <span>{{ attachTodoDueSummary }}</span>
                  </Button>
                </PopoverTrigger>
                <PopoverContent align="start" class="w-popover-sm p-3">
                  <div class="flex flex-col gap-2.5">
                    <div class="text-caption font-medium text-foreground">截止日期</div>
                    <DatePicker v-model="attachTodoDueDate" placeholder="选择日期" />
                    <div class="text-caption font-medium text-foreground">截止时刻</div>
                    <Select v-model="attachTodoDueTimeSlot">
                      <SelectTrigger class="h-control-sm text-caption">
                        <SelectValue placeholder="选择时刻" />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem
                          v-for="slot in TODO_TIME_SLOT_OPTIONS"
                          :key="slot.value"
                          :value="slot.value"
                        >
                          {{ slot.label }}
                        </SelectItem>
                      </SelectContent>
                    </Select>
                    <Button type="button" size="sm" class="h-control-sm text-caption" @click="attachTodoDatePopoverOpen = false">
                      确定
                    </Button>
                  </div>
                </PopoverContent>
              </Popover>
            </div>

            <!-- 条件授权：目标同事无客户权限时提供一键加协作成员 -->
            <label
              v-if="canGrantAttachTodoCollaborator && attachTodoSelectedCandidate !== null"
              class="flex cursor-pointer items-center gap-2 rounded-lg bg-brand/[0.06] px-2.5 py-1.5 text-caption font-medium text-brand"
              data-testid="timeline-quick-attach-todo-grant"
            >
              <Checkbox
                :checked="attachTodoGrantCollaborator"
                @update:checked="attachTodoGrantCollaborator = $event === true"
              />
              <span>
                同时加 {{ attachTodoSelectedCandidate.name }} 为{{ attachTodoRoleInfo.label }}协作成员（可看笔记/记跟进）
              </span>
            </label>
          </div>
        </div>

        <!-- 底部栏：透明智能旅程选择 + 收起 + 单一黑色主按钮 -->
        <div class="flex flex-wrap items-center justify-between gap-2 pt-0.5">
          <div class="flex min-w-0 items-center gap-2">
            <DropdownMenu v-if="!isJourneyLocked && activeJourneys.length > 0">
              <DropdownMenuTrigger as-child>
                <button
                  type="button"
                  class="inline-flex h-control-sm max-w-64 cursor-pointer items-center gap-1.5 rounded-full border border-hairline bg-muted/60 px-2.5 text-caption font-medium text-foreground transition-colors hover:bg-muted max-md:h-control-lg"
                  data-testid="timeline-quick-input-journey"
                >
                  <span
                    class="size-1.5 shrink-0 rounded-full"
                    :class="effectiveJourneyBinding.publicId !== null ? 'bg-brand' : 'bg-muted-foreground/50'"
                    aria-hidden="true"
                  />
                  <span class="truncate">{{ effectiveJourneyBinding.label }}</span>
                  <ChevronDown class="size-3 shrink-0 text-muted-foreground" aria-hidden="true" />
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start" class="min-w-52">
                <DropdownMenuItem
                  v-if="recommendedJourneyId !== null"
                  @select="selectAutoJourney"
                >
                  {{ recommendedJourneyName || '推荐旅程' }} · 自动推荐
                </DropdownMenuItem>
                <DropdownMenuSeparator v-if="recommendedJourneyId !== null" />
                <DropdownMenuItem
                  v-for="journey in activeJourneys"
                  :key="journey.public_id"
                  @select="selectExplicitJourney(journey.public_id)"
                >
                  {{ journey.name }}
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuItem @select="selectCustomerOnlyJourney">
                  不关联旅程（仅客户级）
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>

            <span
              v-else
              class="inline-flex h-7 items-center rounded-full bg-muted/50 px-2.5 text-caption text-muted-foreground"
              data-testid="timeline-quick-input-journey-static"
            >
              {{ effectiveJourneyBinding.label }}
            </span>
          </div>

          <div class="ml-auto flex items-center gap-2">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              class="max-md:min-h-[44px]"
              :disabled="submittingActivity"
              data-testid="timeline-quick-collapse-btn"
              @click="collapse"
            >
              收起
            </Button>
            <Button
              type="submit"
              size="sm"
              class="rounded-full bg-foreground px-4 text-background hover:bg-foreground/90 max-md:min-h-[44px]"
              :loading="submittingActivity"
              aria-keyshortcuts="Meta+Enter Control+Enter"
              data-testid="timeline-quick-input-save"
            >
              <span>保存并联动发送</span>
              <kbd class="ml-1 font-sans text-caption opacity-70 max-md:hidden" aria-hidden="true">⌘↵</kbd>
            </Button>
          </div>
        </div>
      </form>

      <!-- 模式 2：仅内部讨论 -->
      <div v-else-if="activeMode === 'discussion'" class="flex flex-col gap-2" data-testid="timeline-quick-discussion-panel">
        <DiscussionComposer
          ref="discussionComposerRef"
          :entity-type="discussionEntityType"
          :entity-id="discussionEntityId"
          :customer-name="props.customerName"
          :attachable-targets="discussionAttachableTargets"
          placeholder="发内部讨论，敲 @ 提醒同事协同，仅内部可见..."
          submit-label="发送内部讨论"
          :submitting="submittingDiscussion"
          @submit="handleDiscussionSubmit"
          @cancel="collapse"
          @dirty-change="discussionDirty = $event"
        />
      </div>

      <!-- 模式 3：只建待办 -->
      <div v-else class="flex flex-col gap-3" data-testid="timeline-quick-todo-panel">
        <div class="flex flex-col gap-2 sm:flex-row">
          <Select
            :model-value="todoBusinessType"
            @update:model-value="todoBusinessType = toBusinessType($event)"
          >
            <SelectTrigger
              class="h-control w-full bg-card text-caption sm:w-36"
              aria-label="待办业务类型"
              data-testid="timeline-quick-todo-business-type"
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem
                v-for="option in TODO_BUSINESS_TYPE_OPTIONS"
                :key="option.value"
                :value="option.value"
              >
                {{ option.label }}
              </SelectItem>
            </SelectContent>
          </Select>

          <input
            ref="todoInputRef"
            v-model="todoTitle"
            type="text"
            placeholder="输入待办事项，如：周五前确认国产化高可用验收指标…"
            class="h-control min-w-0 flex-1 rounded-lg border border-border bg-card px-3 text-body text-foreground outline-none transition-colors placeholder:text-muted-foreground focus:border-foreground/50 max-md:h-touch-target max-md:text-body-strong"
            :disabled="submittingTodo"
            data-testid="timeline-quick-todo-title"
            @keydown.enter.prevent="handleTodoSubmit"
          />
        </div>

        <label
          v-if="canGrantTodoCollaborator && todoSelectedCandidate !== null"
          class="flex cursor-pointer items-center gap-2 rounded-lg bg-brand/[0.06] px-3 py-2 text-caption font-medium text-brand"
          data-testid="timeline-quick-todo-grant"
        >
          <Checkbox
            :checked="todoGrantCollaborator"
            @update:checked="todoGrantCollaborator = $event === true"
          />
          <span>
            同时加 {{ todoSelectedCandidate.name }} 为{{ todoRoleInfo.label }}协作成员（可看笔记/记跟进）
          </span>
        </label>

        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex flex-wrap items-center gap-2">
            <AssigneePicker
              v-model="todoAssigneeId"
              :entity-type="todoTarget.entityType"
              :entity-id="todoTarget.entityId"
              :business-type="todoBusinessType"
              compact
              prefix-label="执行人："
              @loaded="handleTodoCandidateLoaded"
              @select-candidate="handleTodoCandidateSelected"
            />

            <Popover v-model:open="todoDatePopoverOpen">
              <PopoverTrigger as-child>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  class="h-control-sm gap-1.5 px-2.5 text-caption font-normal tabular-nums max-md:min-h-[44px]"
                  data-testid="timeline-quick-todo-due-trigger"
                >
                  <CalendarClock class="size-icon-xs text-muted-foreground" aria-hidden="true" />
                  <span>截止：{{ todoDueSummary }}</span>
                </Button>
              </PopoverTrigger>
              <PopoverContent align="start" class="w-popover-sm p-3">
                <div class="flex flex-col gap-2.5">
                  <div class="text-caption font-medium text-foreground">截止日期</div>
                  <DatePicker v-model="todoDueDate" placeholder="选择日期" />
                  <div class="text-caption font-medium text-foreground">截止时刻</div>
                  <Select v-model="todoDueTimeSlot">
                    <SelectTrigger class="h-control-sm text-caption">
                      <SelectValue placeholder="选择时刻" />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem
                        v-for="slot in TODO_TIME_SLOT_OPTIONS"
                        :key="slot.value"
                        :value="slot.value"
                      >
                        {{ slot.label }}
                      </SelectItem>
                    </SelectContent>
                  </Select>
                  <Button type="button" size="sm" class="h-control-sm text-caption" @click="todoDatePopoverOpen = false">
                    确定
                  </Button>
                </div>
              </PopoverContent>
            </Popover>

            <Select
              v-if="!isJourneyLocked && props.journeys.length > 0"
              :model-value="todoTargetValue"
              @update:model-value="todoTargetValue = typeof $event === 'string' ? $event : CUSTOMER_TODO_TARGET"
            >
              <SelectTrigger
                class="h-control-sm w-auto min-w-36 max-w-52 px-2.5 text-caption"
                aria-label="待办归属"
                data-testid="timeline-quick-todo-target"
              >
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem :value="CUSTOMER_TODO_TARGET">归属：本客户</SelectItem>
                <SelectItem v-for="journey in props.journeys" :key="journey.public_id" :value="journey.public_id">
                  归属：{{ journey.name }}
                </SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div class="ml-auto flex items-center gap-2">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              class="max-md:min-h-[44px]"
              :disabled="submittingTodo"
              @click="collapse"
            >
              收起
            </Button>
            <Button
              type="button"
              size="sm"
              class="rounded-full bg-foreground px-4 text-background hover:bg-foreground/90 max-md:min-h-[44px]"
              :disabled="submittingTodo || !todoTitle.trim()"
              data-testid="timeline-quick-todo-submit"
              @click="handleTodoSubmit"
            >
              {{ submittingTodo ? '创建中…' : '创建待办' }}
            </Button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
