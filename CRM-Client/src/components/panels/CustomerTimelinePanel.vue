<script setup lang="ts">
/**
 * 全站唯一客户动态面板（CRM-332，对齐设计稿 1 与设计稿 4）：
 * - 顶部单行收起态快捷输入（支持对外跟进 / 仅内部讨论 / 只建待办）
 * - 单行可展开统一待办汇总条（合并跟进下一步与跨角色协作任务）
 * - 筛选栏（全部 / 正式跟进 / 内部讨论 / 协作与里程碑 + 业务旅程下拉 + 关键词搜索）
 * - 按月分组的统一时间线（正式跟进 / 内部讨论 / 待办仅完成轨迹 / 旅程里程碑）
 * - 内置双路径待办完成弹窗（TodoCompleteDialog）与转待办弹窗（CollaborationTodoCreateDialog）
 */
import { computed, nextTick, onBeforeUnmount, ref, watch, type Component } from 'vue'
import { getActivePinia } from 'pinia'
import { watchDebounced } from '@vueuse/core'
import { CheckCircle2, CircleDot, Loader2, MessageSquare, Plus, Search, X } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupInput } from '@/components/ui/input-group'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { DataViewStatePanel } from '@/components/crmwolf'
import customerActivityApi from '@/api/customerActivity'
import type {
  CustomerTimelineActivity,
  CustomerTimelineActivityItem,
  CustomerTimelineDerivedTodo,
  CustomerTimelineItem,
} from '@/api/customerTimeline'
import type { FollowUpTaskItem, TodoCompleteResponse } from '@/api/followUpTask'
import type { DiscussionItem } from '@/api/internalDiscussion'
import type { CustomerTimelineState, CustomerTimelineTarget } from '@/composables/useCustomerTimeline'
import { CustomerTimelineTypeSchema, type CustomerTimelineType } from '@/schemas/customerTimeline'
import type { DealJourney } from '@/schemas/dealJourney'
import { useFollowUpConfirmationStore } from '@/stores/followUpConfirmation'
import {
  getActivityMethodIcon,
  getActivityPrimaryContent,
  getText,
  isActivityFailed,
  isActivityProcessing,
} from '@/utils/activityPrimaryContent'
import {
  JOURNEY_EVENT_ICONS,
  JOURNEY_EVENT_TONES,
  groupTimelineByMonth,
  type QuickInputMode,
  type TimelineTone,
} from '@/utils/customerTimeline'
import { confirmDialog } from '@/utils/confirmDialog'
import CollaborationTodoCreateDialog from '@/components/todo/CollaborationTodoCreateDialog.vue'
import TodoCompleteDialog from '@/components/todo/TodoCompleteDialog.vue'
import type { TodoCompleteTaskInput, TodoEntityOption } from '@/components/todo/todoUtils'
import CustomerTimelineActivityCard from './CustomerTimelineActivityCard.vue'
import CustomerTimelineDiscussionCard from './CustomerTimelineDiscussionCard.vue'
import CustomerTimelineJourneyNode from './CustomerTimelineJourneyNode.vue'
import CustomerTimelineQuickInput from './CustomerTimelineQuickInput.vue'
import CustomerTimelineReadingDialog from './CustomerTimelineReadingDialog.vue'
import CustomerTimelineTodoCompletionRow from './CustomerTimelineTodoCompletionRow.vue'
import TimelinePinnedTodos from './TimelinePinnedTodos.vue'

type TimelineJourneyOption = Pick<DealJourney, 'public_id' | 'name'> & { status?: string }

const props = withDefaults(defineProps<{
  timeline: CustomerTimelineState
  customerId: string
  customerName?: string
  currentUserId: string
  canCreate: boolean
  canManageCustomerMembers?: boolean
  retryingIds?: number[]
  elevated?: boolean
  /** 桌面端显示顶部单行快捷框；移动端由顶栏「+」菜单触发打开。 */
  showQuickInput?: boolean
  journeys?: TimelineJourneyOption[]
  /** 从待办中心/飞书深链进入时预选业务旅程筛选 */
  initialJourneyId?: string | null
  /** 历史兼容保留：锁定到指定旅程 */
  lockedJourneyId?: string | null
  lockedJourneyName?: string
  lockedJourneyStageLabel?: string
  /** 是否显示顶部单行统一待办汇总条 */
  showPinnedTodos?: boolean
  /** 只读快照模式（审批快照等），禁止新建/回复/编辑/删除 */
  readonly?: boolean
  /** 讨论深链定位目标 public_id */
  targetDiscussionId?: string | null
  /** 活动深链定位目标 id */
  targetActivityId?: number | null
  /** 阅读器：手机端用居中弹窗；客户动态桌面端由宿主右栏渲染 */
  reader?: 'dialog' | 'external'
  /** 右栏正在阅读的那一条；时间线里高亮 */
  highlightedReadingId?: string | null
}>(), {
  customerName: '',
  canManageCustomerMembers: false,
  retryingIds: () => [],
  elevated: false,
  showQuickInput: false,
  journeys: () => [],
  initialJourneyId: null,
  lockedJourneyId: null,
  lockedJourneyName: '',
  lockedJourneyStageLabel: '',
  showPinnedTodos: true,
  readonly: false,
  targetDiscussionId: null,
  targetActivityId: null,
  reader: 'dialog',
  highlightedReadingId: null,
})

const emit = defineEmits<{
  add: []
  created: []
  'discussion-mutated': []
  'quick-input-dirty-change': [dirty: boolean]
  process: [activity: CustomerTimelineActivity]
  delete: [activity: CustomerTimelineActivity]
  'view-journey': [journeyPublicId: string]
  'filter-change': []
  'open-reading': [itemId: string, trigger?: HTMLElement]
  'todo-count-change': [payload: { openCount: number; overdueCount: number }]
  'todo-changed': []
  'collaborators-granted': [userIds: number[]]
}>()

const hasPinia = getActivePinia() !== undefined
const confirmationStore = hasPinia ? useFollowUpConfirmationStore() : null

const panelRootRef = ref<HTMLElement | null>(null)
const quickInput = ref<{ expand: (methodOrMode?: string) => Promise<void>; collapse: () => Promise<void> } | null>(null)
const pinnedTodosRef = ref<{ refresh: () => Promise<void> } | null>(null)

// 移动端通过顶栏 `+` 打开统一快捷输入
const mobileQuickInputOpen = ref(false)
const mobileQuickInputMode = ref<QuickInputMode>('activity')

const isJourneyMode = computed(
  () => props.lockedJourneyId !== null && props.lockedJourneyId !== undefined && props.lockedJourneyId !== '',
)

const timelineTarget = computed<CustomerTimelineTarget>(() => (
  isJourneyMode.value && props.lockedJourneyId !== null && props.lockedJourneyId !== ''
    ? { kind: 'journey', journeyId: props.lockedJourneyId }
    : props.customerId
))

const openQuickComposer = async (mode: QuickInputMode): Promise<void> => {
  if (props.readonly) return
  if (!props.showQuickInput) {
    mobileQuickInputMode.value = mode
    mobileQuickInputOpen.value = true
    await nextTick()
  }
  await quickInput.value?.expand(mode)
  panelRootRef.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

const handleEmptyAdd = (): void => {
  if (quickInput.value !== null) {
    void quickInput.value.expand('activity')
  } else if (!props.showQuickInput && !props.readonly) {
    void openQuickComposer('activity')
  } else {
    emit('add')
  }
}

const handleTodoCreated = (): void => {
  void pinnedTodosRef.value?.refresh()
  emit('todo-changed')
}

const refreshTodos = async (): Promise<void> => {
  await pinnedTodosRef.value?.refresh()
}

/** Select sentinel for 「全部业务旅程」; journey public ids are `djy_…`, so it cannot collide. */
const ALL_JOURNEYS = 'all'

const items = computed(() => props.timeline.items.value)
const filter = computed(() => props.timeline.filter.value)
const counts = computed(() => props.timeline.counts.value)
const recommendedJourney = computed(() => props.timeline.recommendedJourney.value)
const monthGroups = computed(() => groupTimelineByMonth(items.value))
const isFiltered = computed(() =>
  filter.value.type !== 'all' || (!isJourneyMode.value && filter.value.journeyId !== null) || filter.value.keyword !== '',
)
const showFilters = computed(() => props.timeline.unfilteredTotal.value > 0 || isFiltered.value)

const typeOptions = computed<{ value: CustomerTimelineType; label: string }[]>(() => [
  { value: 'all', label: `全部 ${counts.value.all}` },
  { value: 'activity', label: `正式跟进 ${counts.value.activity}` },
  { value: 'discussion', label: `内部讨论 ${counts.value.discussion}` },
  { value: 'journey', label: `协作与里程碑 ${counts.value.journey}` },
])

const allJourneysLabel = computed(() => `全部业务旅程 (${props.timeline.journeyOptions.value.length})`)
const searchPlaceholder = computed(() => '搜索跟进、评论与完成备注...')

const changeFilter = (next: { type?: CustomerTimelineType; journeyId?: string | null; keyword?: string }): void => {
  const current = filter.value
  const type = next.type ?? current.type
  const journeyId = isJourneyMode.value
    ? null
    : (next.journeyId !== undefined ? next.journeyId : current.journeyId)
  const keyword = next.keyword ?? current.keyword
  if (type === current.type && journeyId === current.journeyId && keyword === current.keyword) return
  props.timeline.setFilter({ type, journeyId, keyword })
  emit('filter-change')
}

const changeType = (value: unknown): void => {
  const parsed = CustomerTimelineTypeSchema.safeParse(value)
  if (parsed.success) changeFilter({ type: parsed.data })
}

// 从待办中心/飞书深链进入时按 initialJourneyId 自动预选业务旅程筛选
watch(
  () => props.initialJourneyId,
  (nextJourneyId) => {
    if (isJourneyMode.value) return
    const normalized = nextJourneyId !== null && nextJourneyId !== undefined && nextJourneyId.trim() !== ''
      ? nextJourneyId.trim()
      : null
    if (normalized !== null && filter.value.journeyId !== normalized) {
      props.timeline.setFilter({ ...filter.value, journeyId: normalized })
      emit('filter-change')
    }
  },
  { immediate: true },
)

// Typed search text; applied to the filter after a pause so each keystroke does not refetch.
const searchText = ref(filter.value.keyword)
watchDebounced(searchText, (value) => changeFilter({ keyword: value.trim() }), { debounce: 300 })
watch(() => filter.value.keyword, (keyword) => {
  if (keyword !== searchText.value.trim()) searchText.value = keyword
})

const resetFilter = (): void => {
  props.timeline.setFilter({ type: 'all', journeyId: null, keyword: '' })
  emit('filter-change')
}

// ==================== 讨论与跟进深链高亮定位 ====================
const highlightedDiscussionId = ref<string | null>(null)
const highlightedActivityDomId = ref<string | null>(null)
let highlightTimer: number | undefined
let activityHighlightTimer: number | undefined
const focusedTargetKey = ref<string | null>(null)
const autoSwitchedTargetKey = ref<string | null>(null)
const autoLoadAttempts = ref(0)
const focusedActivityKey = ref<string | null>(null)
const activityLoadAttempts = ref(0)
const MAX_DEEP_LINK_PAGES = 5

const deepLinkKey = computed(() => {
  const id = (props.targetDiscussionId ?? '').trim()
  if (id === '') return ''
  return `${props.customerId}|${props.lockedJourneyId ?? ''}|${id}`
})

const hasDiscussionInLoaded = (publicId: string): boolean => items.value.some((item) => {
  if (item.kind === 'discussion') {
    return item.discussion.public_id === publicId
      || item.discussion.replies.some((reply) => reply.public_id === publicId)
  }
  if (item.kind === 'activity') {
    return item.activity.comments.some((comment) => comment.public_id === publicId)
  }
  return false
})

const focusDiscussionElement = async (publicId: string): Promise<boolean> => {
  await nextTick()
  const selector = `[data-discussion-id="${CSS.escape(publicId)}"]`
  const el = panelRootRef.value?.querySelector<HTMLElement>(selector)
    ?? document.querySelector<HTMLElement>(selector)
  if (el === null) return false
  highlightedDiscussionId.value = publicId
  el.scrollIntoView({ behavior: 'smooth', block: 'center' })
  if (highlightTimer !== undefined) {
    window.clearTimeout(highlightTimer)
  }
  highlightTimer = window.setTimeout(() => {
    highlightedDiscussionId.value = null
  }, 4000)
  return true
}

watch(
  deepLinkKey,
  () => {
    focusedTargetKey.value = null
    autoSwitchedTargetKey.value = null
    autoLoadAttempts.value = 0
  },
)

watch(
  [deepLinkKey, items],
  async () => {
    const key = deepLinkKey.value
    const targetId = (props.targetDiscussionId ?? '').trim()
    if (key === '' || targetId === '' || focusedTargetKey.value === key) return

    if (hasDiscussionInLoaded(targetId)) {
      const focused = await focusDiscussionElement(targetId)
      if (focused) {
        focusedTargetKey.value = key
      }
      return
    }

    if (counts.value.discussion > 0 && filter.value.type !== 'discussion' && autoSwitchedTargetKey.value !== key) {
      autoSwitchedTargetKey.value = key
      props.timeline.setFilter({ type: 'discussion', journeyId: filter.value.journeyId, keyword: '' })
      emit('filter-change')
      return
    }

    if (
      props.timeline.hasMore.value
      && !props.timeline.loadingMore.value
      && autoLoadAttempts.value < MAX_DEEP_LINK_PAGES
    ) {
      autoLoadAttempts.value += 1
      await props.timeline.loadMore(timelineTarget.value)
    }
  },
  { immediate: true },
)

const activityDeepLinkKey = computed(() => {
  if (props.targetActivityId === null || props.targetActivityId === undefined) return ''
  return `${props.customerId}|${props.targetActivityId}`
})

watch(activityDeepLinkKey, () => {
  focusedActivityKey.value = null
  activityLoadAttempts.value = 0
})

watch(
  [activityDeepLinkKey, items],
  async () => {
    const key = activityDeepLinkKey.value
    const actId = props.targetActivityId
    if (key === '' || actId === null || actId === undefined || focusedActivityKey.value === key) return

    const domId = `activity:${actId}`
    const exists = items.value.some((item) => item.kind === 'activity' && item.activity.id === actId)
    if (exists) {
      await nextTick()
      const selector = `[data-activity-id="${CSS.escape(domId)}"]`
      const el = panelRootRef.value?.querySelector<HTMLElement>(selector)
        ?? document.querySelector<HTMLElement>(selector)
      if (el !== null) {
        highlightedActivityDomId.value = domId
        el.scrollIntoView({ behavior: 'smooth', block: 'center' })
        if (activityHighlightTimer !== undefined) window.clearTimeout(activityHighlightTimer)
        activityHighlightTimer = window.setTimeout(() => {
          highlightedActivityDomId.value = null
        }, 4000)
        focusedActivityKey.value = key
      }
      return
    }

    if (
      props.timeline.hasMore.value
      && !props.timeline.loadingMore.value
      && activityLoadAttempts.value < MAX_DEEP_LINK_PAGES
    ) {
      activityLoadAttempts.value += 1
      await props.timeline.loadMore(timelineTarget.value)
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  if (highlightTimer !== undefined) window.clearTimeout(highlightTimer)
  if (activityHighlightTimer !== undefined) window.clearTimeout(activityHighlightTimer)
})

// ==================== 双路径待办完成弹窗（Q3=A） ====================
const completeDialogOpen = ref(false)
const completingTodoTask = ref<TodoCompleteTaskInput | null>(null)
const completeDialogDefaultJourneyId = ref<string | null>(null)

function openCompleteTodoFromTask(task: FollowUpTaskItem): void {
  completingTodoTask.value = {
    public_id: task.public_id,
    title: task.title,
    business_type: task.business_type ?? null,
    business_type_label: task.business_type_label ?? null,
    due_at: task.due_at,
    status: task.status,
    customer: task.customer ?? {
      public_id: props.customerId,
      name: props.customerName,
      account_name: props.customerName,
    },
    creator_info: task.creator_info ? { id: task.creator_info.id, name: task.creator_info.name } : null,
    linked_entity: task.linked_entity ?? null,
    ...(task.is_external_business_type !== undefined ? { is_external_business_type: task.is_external_business_type } : {}),
    ...(task.can_create_activity_on_customer !== undefined ? { can_create_activity_on_customer: task.can_create_activity_on_customer } : {}),
  }
  completeDialogDefaultJourneyId.value = props.lockedJourneyId ?? filter.value.journeyId ?? recommendedJourney.value.publicId
  completeDialogOpen.value = true
}

function openCompleteTodoFromDerived(
  todo: CustomerTimelineDerivedTodo,
  journeyPublicId: string | null = null,
): void {
  completingTodoTask.value = {
    public_id: todo.public_id,
    title: todo.title,
    business_type: todo.business_type,
    business_type_label: todo.business_type_label,
    due_at: todo.due_at ?? null,
    status: todo.status,
    customer: {
      public_id: props.customerId,
      name: props.customerName,
      account_name: props.customerName,
    },
    creator_info: null,
    linked_entity: null,
    is_external_business_type: todo.is_external_business_type,
    can_create_activity_on_customer: todo.can_create_activity_on_customer,
  }
  completeDialogDefaultJourneyId.value = journeyPublicId ?? props.lockedJourneyId ?? filter.value.journeyId ?? recommendedJourney.value.publicId
  completeDialogOpen.value = true
}

async function handleTodoCompleted(response: TodoCompleteResponse): Promise<void> {
  completeDialogOpen.value = false
  completingTodoTask.value = null
  if (response.granted_collaborator_user_ids.length > 0) {
    emit('collaborators-granted', response.granted_collaborator_user_ids)
  }
  if (confirmationStore) void confirmationStore.fetchUrgentSummary().catch(() => undefined)
  await pinnedTodosRef.value?.refresh()
  if (response.activity_id !== null) {
    emit('created')
  } else {
    emit('discussion-mutated')
  }
  emit('todo-changed')
}

// ==================== 一键转待办（活动 / 讨论 -> 协作待办弹窗） ====================
const convertTodoDialogOpen = ref(false)
const convertSourceQuote = ref<{ kindLabel: string; snippet: string } | null>(null)
const convertSourceActivityId = ref<number | null>(null)
const convertSourceDiscussionPublicId = ref<string | null>(null)
const convertDefaultTitle = ref<string | null>(null)

const convertLockedEntity = computed<TodoEntityOption>(() => {
  if (isJourneyMode.value && props.lockedJourneyId !== null && props.lockedJourneyId !== '') {
    return {
      entityType: 'DEAL_JOURNEY',
      entityId: props.lockedJourneyId,
      label: props.lockedJourneyName || '当前业务旅程',
      typeLabel: '旅程',
    }
  }
  return {
    entityType: 'CUSTOMER',
    entityId: props.customerId,
    label: props.customerName || '当前客户',
    typeLabel: '客户',
  }
})

function openConvertFromActivity(activity: CustomerTimelineActivity): void {
  const raw = (activity.display_summary || activity.source_content || '').trim()
  const snippet = raw.length > 90 ? `${raw.slice(0, 90)}…` : raw
  convertSourceQuote.value = { kindLabel: '源于跟进', snippet }
  convertSourceActivityId.value = activity.id
  convertSourceDiscussionPublicId.value = null
  convertDefaultTitle.value = null
  convertTodoDialogOpen.value = true
}

function openConvertFromDiscussion(discussion: DiscussionItem): void {
  const raw = discussion.content.trim()
  const snippet = raw.length > 90 ? `${raw.slice(0, 90)}…` : raw
  convertSourceQuote.value = { kindLabel: '源于内部讨论', snippet }
  convertSourceActivityId.value = null
  convertSourceDiscussionPublicId.value = discussion.public_id
  convertDefaultTitle.value = null
  convertTodoDialogOpen.value = true
}

async function handleConvertTodoSaved(): Promise<void> {
  convertTodoDialogOpen.value = false
  await pinnedTodosRef.value?.refresh()
  emit('discussion-mutated')
  emit('todo-changed')
}

// ==================== 展开 & 操作 ====================
const expandedIds = ref(new Set<string>())
const toggleExpanded = (id: string): void => {
  if (!expandedIds.value.delete(id)) expandedIds.value.add(id)
}

const canDelete = (activity: CustomerTimelineActivity): boolean =>
  !props.readonly && props.currentUserId !== '' && String(activity.creator_id) === props.currentUserId
const canProcess = (activity: CustomerTimelineActivity): boolean =>
  !props.readonly && getText(activity.customer_id) !== '' && isActivityFailed(activity)

interface TimelineNodeVisual {
  icon: Component
  tone: TimelineTone | undefined
  spinning: boolean
}

const getNodeVisual = (item: CustomerTimelineItem): TimelineNodeVisual => {
  if (item.kind === 'discussion') {
    return {
      icon: MessageSquare,
      tone: 'brand',
      spinning: false,
    }
  }
  if (item.kind === 'todo_completion') {
    return {
      icon: CheckCircle2,
      tone: 'success',
      spinning: false,
    }
  }
  if (item.kind === 'journey_event') {
    return {
      icon: JOURNEY_EVENT_ICONS[item.event_type] ?? CircleDot,
      tone: JOURNEY_EVENT_TONES[item.event_type] === 'info' ? undefined : JOURNEY_EVENT_TONES[item.event_type] ?? 'neutral',
      spinning: false,
    }
  }
  if (isActivityProcessing(item.activity)) return { icon: Loader2, tone: undefined, spinning: true }
  return {
    icon: getActivityMethodIcon(item.activity),
    tone: isActivityFailed(item.activity) ? 'danger' : 'info',
    spinning: false,
  }
}

// Q2=A 删除影响提示：删除前查询内部评论与衍生待办数量
const handleDelete = async (activity: CustomerTimelineActivity): Promise<void> => {
  let impact: { comment_count: number; derived_todo_count: number } | null = null
  try {
    impact = (await customerActivityApi.getDeleteImpact(activity.id)) ?? null
  } catch {
    impact = null
  }

  let message: string
  if (impact !== null && (impact.comment_count > 0 || impact.derived_todo_count > 0)) {
    message = `该跟进包含 ${impact.comment_count} 条内部评论和 ${impact.derived_todo_count} 条衍生待办。删除后将同步清理评论及未处理 @提醒，衍生待办将继续保留在待办中心。`
  } else {
    const method = getText(activity.method) || '该条活动'
    const content = getActivityPrimaryContent(activity, { markdown: true }).trim()
    const summary = content !== '' ? `“${content.slice(0, 40)}${content.length > 40 ? '…' : ''}”` : method
    message = `确定删除客户跟进吗？${method}，${summary}。删除后无法恢复。`
  }

  const confirmed = await confirmDialog(
    message,
    '删除客户跟进',
    { variant: 'destructive', confirmText: '删除' },
  )
  if (confirmed) emit('delete', activity)
}

const handleProcess = (activity: CustomerTimelineActivity): void => {
  if (props.retryingIds.includes(activity.id)) return
  emit('process', activity)
}

const handleDiscussionDeleted = (publicId: string): void => {
  props.timeline.removeDiscussion(publicId)
}

// ==================== 阅读器（仅对正式跟进翻页） ====================
const readingId = ref<string | null>(null)
const activityItems = computed(() =>
  items.value.filter((item): item is CustomerTimelineActivityItem => item.kind === 'activity'),
)
const readingIndex = computed(() => activityItems.value.findIndex((item) => item.id === readingId.value))
const readingItem = computed(() => activityItems.value[readingIndex.value] ?? null)
const readingHasNext = computed(() =>
  readingIndex.value >= 0 && (readingIndex.value < activityItems.value.length - 1 || props.timeline.hasMore.value),
)

const showNextReading = async (): Promise<void> => {
  const currentId = readingId.value
  while (readingIndex.value === activityItems.value.length - 1 && props.timeline.hasMore.value) {
    const loaded = items.value.length
    await props.timeline.loadMore(timelineTarget.value)
    if (readingId.value !== currentId || items.value.length === loaded) return
  }
  const next = activityItems.value[readingIndex.value + 1]
  if (next !== undefined) readingId.value = next.id
}

const showPrevReading = (): void => {
  const prev = activityItems.value[readingIndex.value - 1]
  if (prev !== undefined) readingId.value = prev.id
}

const openReading = (itemId: string, trigger?: HTMLElement): void => {
  readingId.value = itemId
  if (props.reader === 'external') emit('open-reading', itemId, trigger)
}

const closeReading = (): void => {
  readingId.value = null
}

const readingTotal = computed(() => activityItems.value.length)
const readingCanDelete = computed(() => readingItem.value !== null && canDelete(readingItem.value.activity))
const readingCanProcess = computed(() => readingItem.value !== null && canProcess(readingItem.value.activity))

defineExpose({
  readingItem,
  readingIndex,
  readingTotal,
  readingCanDelete,
  readingCanProcess,
  readingHasNext,
  showPrevReading,
  showNextReading,
  openReading,
  closeReading,
  refreshTodos,
  openQuickComposer,
  processReading: (): void => {
    if (readingItem.value !== null) handleProcess(readingItem.value.activity)
  },
  deleteReading: (): void => {
    if (readingItem.value !== null) void handleDelete(readingItem.value.activity)
  },
})
</script>

<template>
  <section ref="panelRootRef" class="customer-timeline" data-testid="customer-timeline-panel">
    <!-- 顶部单行快捷输入（桌面默认收起；移动端通过顶栏 + 展开） -->
    <CustomerTimelineQuickInput
      v-if="(showQuickInput || mobileQuickInputOpen) && !readonly"
      ref="quickInput"
      :customer-id="customerId"
      :customer-name="props.customerName"
      :journeys="props.journeys"
      :recommended-journey="recommendedJourney"
      :locked-journey-id="props.lockedJourneyId"
      :locked-journey-name="props.lockedJourneyName"
      :can-create-activity="canCreate"
      :can-manage-customer-members="props.canManageCustomerMembers"
      :default-expanded="!showQuickInput && mobileQuickInputOpen"
      :initial-mode="mobileQuickInputMode"
      @success="emit('created')"
      @discussion-created="emit('discussion-mutated')"
      @todo-created="handleTodoCreated"
      @collaborators-granted="emit('collaborators-granted', $event)"
      @dirty-change="emit('quick-input-dirty-change', $event)"
      @collapsed="mobileQuickInputOpen = false"
    />

    <!-- 顶部单行可展开「统一待办汇总条」 -->
    <TimelinePinnedTodos
      v-if="showPinnedTodos"
      ref="pinnedTodosRef"
      :mode="isJourneyMode ? 'journey' : 'customer'"
      :customer-id="customerId"
      :journey-id="props.lockedJourneyId"
      :readonly="props.readonly"
      :elevated="props.elevated"
      @count-change="emit('todo-count-change', $event)"
      @changed="emit('todo-changed')"
      @request-complete="openCompleteTodoFromTask"
    />

    <!-- 类型筛选 + 业务旅程下拉 + 关键词搜索 -->
    <div v-if="showFilters" class="customer-timeline__filters">
      <Tabs :model-value="filter.type" class="customer-timeline__type-tabs w-auto" @update:model-value="changeType">
        <TabsList
          aria-label="动态类型"
          class="customer-timeline__type-list gap-0.5 rounded-pill bg-[var(--surface-segmented)]"
        >
          <TabsTrigger
            v-for="option in typeOptions"
            :key="option.value"
            :value="option.value"
            :data-testid="`timeline-filter-${option.value}`"
            class="customer-timeline__type-trigger rounded-pill border border-transparent bg-transparent text-muted-foreground transition-colors hover:text-foreground data-[state=active]:border-hairline data-[state=active]:bg-foreground data-[state=active]:text-background"
          >
            {{ option.label }}
          </TabsTrigger>
        </TabsList>
      </Tabs>
      <Select
        v-if="!isJourneyMode && (timeline.journeyOptions.value.length > 0 || filter.journeyId !== null)"
        :model-value="filter.journeyId ?? ALL_JOURNEYS"
        @update:model-value="changeFilter({ journeyId: $event === ALL_JOURNEYS || typeof $event !== 'string' ? null : $event })"
      >
        <SelectTrigger class="customer-timeline__journey-select" aria-label="业务旅程筛选" data-testid="timeline-journey-filter">
          <SelectValue :placeholder="allJourneysLabel" />
        </SelectTrigger>
        <SelectContent>
          <SelectItem :value="ALL_JOURNEYS">{{ allJourneysLabel }}</SelectItem>
          <SelectItem v-for="option in timeline.journeyOptions.value" :key="option.public_id" :value="option.public_id">
            {{ option.name }} · {{ option.count }}
          </SelectItem>
        </SelectContent>
      </Select>
      <InputGroup class="customer-timeline__search h-control rounded-pill border-hairline" role="search">
        <InputGroupAddon align="inline-start">
          <Search class="customer-timeline__button-icon text-muted-foreground" aria-hidden="true" />
        </InputGroupAddon>
        <InputGroupInput
          v-model="searchText"
          class="text-body max-md:text-body-strong"
          :placeholder="searchPlaceholder"
          aria-label="搜索动态"
          autocomplete="off"
          data-testid="timeline-search"
        />
        <InputGroupAddon v-if="searchText !== ''" align="inline-end">
          <InputGroupButton
            type="button"
            variant="ghost"
            size="icon-xs"
            aria-label="清空搜索"
            data-testid="timeline-search-clear"
            @click="searchText = ''"
          >
            <X class="customer-timeline__button-icon" aria-hidden="true" />
          </InputGroupButton>
        </InputGroupAddon>
      </InputGroup>
    </div>

    <DataViewStatePanel
      v-if="items.length === 0 && isFiltered"
      state="empty"
      :empty-title="filter.keyword !== '' ? `没有找到与“${filter.keyword}”相关的动态` : '没有符合筛选的动态'"
      density="compact"
      data-testid="timeline-filtered-empty"
    >
      <template #empty-action>
        <Button variant="outline" size="sm" @click="resetFilter">重置筛选</Button>
      </template>
    </DataViewStatePanel>
    <DataViewStatePanel
      v-else-if="items.length === 0"
      state="empty"
      empty-title="还没有客户动态"
      density="compact"
      data-testid="timeline-empty"
    >
      <template v-if="canCreate && !readonly" #empty-action>
        <Button variant="outline" size="sm" @click="handleEmptyAdd">
          <Plus class="customer-timeline__button-icon" />
          记录跟进
        </Button>
      </template>
    </DataViewStatePanel>

    <template v-else>
      <section
        v-for="group in monthGroups"
        :key="group.key"
        class="customer-timeline__month"
        data-testid="timeline-month"
      >
        <h4 class="customer-timeline__month-label">{{ group.label }}</h4>
        <ol class="customer-timeline__list">
          <li
            v-for="item in group.items"
            :key="item.id"
            class="customer-timeline__entry"
          >
            <span class="customer-timeline__node" aria-hidden="true">
              <span
                class="customer-timeline__node-surface"
                :class="{ 'tone-surface': getNodeVisual(item).tone !== undefined }"
                :data-tone="getNodeVisual(item).tone"
              >
                <component
                  :is="getNodeVisual(item).icon"
                  class="customer-timeline__node-icon"
                  :class="{ 'is-spinning': getNodeVisual(item).spinning }"
                />
              </span>
            </span>

            <CustomerTimelineActivityCard
              v-if="item.kind === 'activity'"
              :item="item"
              :expanded="expandedIds.has(item.id)"
              :highlighted="highlightedReadingId === item.id || highlightedActivityDomId === item.id"
              :can-delete="canDelete(item.activity)"
              :can-process="canProcess(item.activity)"
              :retrying="props.retryingIds.includes(item.activity.id)"
              :readonly="props.readonly"
              :customer-name="props.customerName"
              :highlighted-discussion-id="highlightedDiscussionId"
              @toggle="toggleExpanded(item.id)"
              @open-reading="openReading(item.id, $event)"
              @process="handleProcess(item.activity)"
              @delete="handleDelete(item.activity)"
              @view-journey="emit('view-journey', $event)"
              @comment-created="emit('discussion-mutated')"
              @comment-mutated="emit('discussion-mutated')"
              @collaborators-granted="emit('collaborators-granted', $event)"
              @complete-todo="openCompleteTodoFromDerived($event, item.journey?.public_id ?? null)"
              @convert-to-todo="openConvertFromActivity"
            />
            <CustomerTimelineDiscussionCard
              v-else-if="item.kind === 'discussion'"
              :item="item"
              :customer-name="props.customerName"
              :is-journey-mode="isJourneyMode"
              :readonly="props.readonly"
              :highlighted-public-id="highlightedDiscussionId"
              @view-journey="emit('view-journey', $event)"
              @collaborators-granted="emit('collaborators-granted', $event)"
              @deleted="handleDiscussionDeleted"
              @mutated="emit('discussion-mutated')"
              @complete-todo="openCompleteTodoFromDerived($event, item.journey?.public_id ?? null)"
              @convert-to-todo="openConvertFromDiscussion"
            />
            <CustomerTimelineTodoCompletionRow
              v-else-if="item.kind === 'todo_completion'"
              :item="item"
            />
            <CustomerTimelineJourneyNode
              v-else
              :item="item"
              @view-journey="emit('view-journey', $event)"
            />
          </li>
        </ol>
      </section>

      <div v-if="timeline.hasMore.value || timeline.loadMoreError.value" class="customer-timeline__more">
        <span v-if="timeline.loadMoreError.value" class="customer-timeline__more-error" data-tone="danger">
          加载失败
        </span>
        <Button
          variant="outline"
          size="sm"
          :disabled="timeline.loadingMore.value"
          data-testid="timeline-load-more"
          @click="timeline.loadMore(timelineTarget)"
        >
          <Loader2 v-if="timeline.loadingMore.value" class="customer-timeline__button-icon is-spinning" />
          {{ timeline.loadMoreError.value ? '重试' : '加载更多' }}
        </Button>
      </div>
    </template>

    <CustomerTimelineReadingDialog
      v-if="reader === 'dialog'"
      :open="readingItem !== null"
      :item="readingItem"
      :has-prev="readingIndex > 0"
      :has-next="readingHasNext"
      :loading-next="timeline.loadingMore.value"
      :can-delete="readingItem !== null && canDelete(readingItem.activity)"
      :can-process="readingItem !== null && canProcess(readingItem.activity)"
      :retrying="readingItem !== null && props.retryingIds.includes(readingItem.activity.id)"
      :elevated="props.elevated"
      @update:open="!$event && (readingId = null)"
      @prev="showPrevReading"
      @next="showNextReading"
      @process="readingItem !== null && handleProcess(readingItem.activity)"
      @delete="readingItem !== null && handleDelete(readingItem.activity)"
      @view-journey="readingId = null; emit('view-journey', $event)"
    />

    <!-- 双路径待办完成弹窗（Q3=A） -->
    <TodoCompleteDialog
      v-if="!readonly"
      v-model:open="completeDialogOpen"
      :task="completingTodoTask"
      :customer-public-id="customerId"
      :customer-name="props.customerName"
      :default-deal-journey-public-id="completeDialogDefaultJourneyId"
      :elevated="true"
      @completed="handleTodoCompleted"
    />

    <!-- 一键转待办弹窗（从跟进或内部讨论衍生） -->
    <CollaborationTodoCreateDialog
      v-if="!readonly"
      v-model:open="convertTodoDialogOpen"
      mode="create"
      :locked-entity="convertLockedEntity"
      :source-quote="convertSourceQuote"
      :source-activity-id="convertSourceActivityId"
      :source-discussion-public-id="convertSourceDiscussionPublicId"
      :default-title="convertDefaultTitle"
      :elevated="true"
      @saved="handleConvertTodoSaved"
    />
  </section>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.customer-timeline {
  display: grid;
  gap: $space-3;
  padding: $space-4;
}

@media (min-width: $bp-sm) {
  .customer-timeline {
    padding: 0;
  }
}

.customer-timeline__filters {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: $space-2;
}

.customer-timeline__search {
  width: 240px;
  margin-left: auto;
}

.customer-timeline__type-list {
  height: 32px;
  padding: 3px;
}

.customer-timeline__type-trigger {
  height: 26px;
  padding: 0 $space-3;
  font-size: var(--font-size-control-sm);
  font-variant-numeric: tabular-nums;
}

.customer-timeline__journey-select {
  width: auto;
  min-width: 150px;
  max-width: 240px;
}

.customer-timeline__month {
  display: grid;
  gap: $space-2;
}

.customer-timeline__month-label {
  margin: $space-2 0 0;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-control-sm);
  font-weight: 600;
}

.customer-timeline__list {
  position: relative;
  display: grid;
  gap: $space-2;
  margin: 0;
  padding: 0;
  list-style: none;
}

.customer-timeline__entry {
  position: relative;
  display: grid;
  grid-template-columns: 28px minmax(0, 1fr);
  align-items: start;
  gap: $space-2;
}

.customer-timeline__node {
  position: relative;
  display: grid;
  width: 28px;
  height: 28px;
  margin-top: 10px;
  border-radius: 50%;
  background: hsl(var(--card));
}

.customer-timeline__node-surface {
  display: grid;
  place-items: center;
  width: 100%;
  height: 100%;
  border-radius: 50%;

  &:not([data-tone]) {
    background: hsl(var(--muted));
    color: hsl(var(--muted-foreground));
  }
}

.customer-timeline__node-icon {
  width: var(--icon-xs);
  height: var(--icon-xs);
}

.customer-timeline__more {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: $space-2;
}

.customer-timeline__more-error {
  font-size: var(--font-size-caption);
}

.customer-timeline__button-icon {
  width: var(--icon-xs);
  height: var(--icon-xs);
  margin-right: $space-1;
}

.is-spinning {
  animation: customer-timeline-spin 1s linear infinite;
}

@keyframes customer-timeline-spin {
  to { transform: rotate(360deg); }
}

@media (max-width: 767px) {
  .customer-timeline {
    padding: var(--mobile-body-top) var(--mobile-page-x) var(--mobile-body-bottom);
  }

  .customer-timeline__type-tabs {
    width: 100%;
    max-width: 100%;
    overflow-x: auto;
  }

  .customer-timeline__type-list {
    width: max-content;
    min-width: 100%;
  }

  .customer-timeline__type-trigger {
    flex: 1 0 auto;
    padding: 0 $space-2;
    font-size: var(--font-size-caption);
  }

  .customer-timeline__journey-select,
  .customer-timeline__search {
    max-width: 100%;
  }

  .customer-timeline__search {
    width: 100%;
    margin-left: 0;
  }

  .customer-timeline__entry {
    grid-template-columns: minmax(0, 1fr);
  }

  .customer-timeline__node {
    display: none;
  }
}
</style>
