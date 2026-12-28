<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { getActivePinia } from 'pinia'
import {
  AlertTriangle,
  CalendarClock,
  Check,
  CheckSquare,
  Info,
  MoreHorizontal,
  Pencil,
  Plus,
  XCircle,
} from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { Button } from '@/components/ui/button'
import { DetailGroup } from '@/components/ui/detail-sheet'
import { DatePicker } from '@/components/ui/date-picker'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import {
  followUpTaskApi,
  type FollowUpTaskItem,
  type FollowUpTaskLinkedEntityType,
} from '@/api/followUpTask'
import { useUserStore } from '@/stores/user'
import { useFollowUpConfirmationStore } from '@/stores/followUpConfirmation'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { handleApiError } from '@/utils/errorHandler'
import { confirmDialog } from '@/utils/confirmDialog'
import AssigneePicker from './AssigneePicker.vue'
import CollaborationTodoCreateDialog from './CollaborationTodoCreateDialog.vue'
import {
  combineDueDateAndTime,
  defaultCollaborationDueParts,
  formatRelativeTodoDue,
  formatShortDueDateLabel,
  TODO_ENTITY_SHORT_LABELS,
  TODO_TIME_SLOT_OPTIONS,
  type TodoEntityOption,
} from './todoUtils'

interface Props {
  entityType: FollowUpTaskLinkedEntityType
  entityId: string | number
  entityLabel?: string
  journeyChainId?: string | number | null
  chainEntities?: readonly TodoEntityOption[]
  title?: string
  showGuardrailNote?: boolean
  readonly?: boolean | undefined
}

const props = withDefaults(defineProps<Props>(), {
  entityLabel: '',
  journeyChainId: null,
  chainEntities: () => [],
  title: '',
  showGuardrailNote: false,
  readonly: false,
})

const emit = defineEmits<{
  'count-change': [payload: { openCount: number; overdueCount: number }]
  changed: []
}>()

const isMobile = useMobileViewport()
const hasPinia = getActivePinia() !== undefined
const userStore = hasPinia ? useUserStore() : null
const confirmationStore = hasPinia ? useFollowUpConfirmationStore() : null

const loading = ref(false)
const items = ref<FollowUpTaskItem[]>([])
const showCompleted = ref(false)
const completingIds = ref<Set<string>>(new Set())

// Desktop inline create state (T4: expand compact inline entry box at top of group)
const inlineCreateOpen = ref(false)
const inlineTitle = ref('')
const inlineChainIndex = ref('0')
const inlineAssigneeId = ref('')
const inlineDueDate = ref<Date | null>(null)
const inlineDueTimeSlot = ref('18:00')
const inlineDatePopoverOpen = ref(false)
const inlineSubmitting = ref(false)

// Dialog state (for mobile + creation & desktop/mobile editing)
const dialogOpen = ref(false)
const dialogMode = ref<'create' | 'edit'>('create')
const editingTask = ref<FollowUpTaskItem | null>(null)

const isJourneyChainMode = computed(
  () => props.journeyChainId !== null && props.journeyChainId !== undefined && String(props.journeyChainId).trim() !== '',
)

const resolvedTitle = computed(() => {
  if (props.title) return props.title
  return isJourneyChainMode.value ? '交易链协作待办' : '协作待办'
})

const availableChainOptions = computed<TodoEntityOption[]>(() => {
  if (props.chainEntities.length > 0) return [...props.chainEntities]
  return [
    {
      entityType: props.entityType,
      entityId: props.entityId,
      label: props.entityLabel || TODO_ENTITY_SHORT_LABELS[props.entityType],
      typeLabel: TODO_ENTITY_SHORT_LABELS[props.entityType],
    },
  ]
})

const activeInlineEntity = computed<TodoEntityOption>(() => {
  const idx = Number.parseInt(inlineChainIndex.value, 10) || 0
  return availableChainOptions.value[idx] ?? availableChainOptions.value[0] ?? {
    entityType: props.entityType,
    entityId: props.entityId,
    label: props.entityLabel || TODO_ENTITY_SHORT_LABELS[props.entityType],
    typeLabel: TODO_ENTITY_SHORT_LABELS[props.entityType],
  }
})

const lockedEntityForDialog = computed<TodoEntityOption | null>(() => {
  if (isJourneyChainMode.value && props.chainEntities.length > 1) return null
  return availableChainOptions.value[0] ?? null
})

const openItems = computed(() => items.value.filter((item) => item.status === 'OPEN'))
const closedItems = computed(() => items.value.filter((item) => item.status !== 'OPEN'))
const visibleItems = computed(() => (showCompleted.value ? items.value : openItems.value))

const overdueCount = computed(() =>
  openItems.value.filter((item) => formatRelativeTodoDue(item.due_at, item.status).tone === 'overdue').length,
)

const inlineDueSummary = computed(() => formatShortDueDateLabel(inlineDueDate.value, inlineDueTimeSlot.value))

const queryKey = computed(() => {
  if (isJourneyChainMode.value) return `chain:${String(props.journeyChainId)}`
  if (props.entityId === '' || props.entityId === 0) return ''
  return `entity:${props.entityType}:${String(props.entityId)}`
})

let fetchSeq = 0

async function loadTodos(): Promise<void> {
  if (!queryKey.value) {
    items.value = []
    emit('count-change', { openCount: 0, overdueCount: 0 })
    return
  }
  const currentSeq = ++fetchSeq
  loading.value = true
  try {
    const chainId = props.journeyChainId
    const response = await followUpTaskApi.list(
      chainId !== null && chainId !== undefined && String(chainId).trim() !== ''
        ? {
            journey_chain_id: chainId,
            status: 'all',
            task_kind: 'collaboration',
            limit: 100,
          }
        : {
            linked_entity_type: props.entityType,
            linked_entity_id: props.entityId,
            status: 'all',
            task_kind: 'collaboration',
            limit: 100,
          },
    )
    if (currentSeq !== fetchSeq) return
    items.value = response.items
    emit('count-change', {
      openCount: openItems.value.length,
      overdueCount: overdueCount.value,
    })
  } catch {
    if (currentSeq === fetchSeq) {
      items.value = []
    }
  } finally {
    if (currentSeq === fetchSeq) {
      loading.value = false
    }
  }
}

watch(queryKey, () => {
  inlineCreateOpen.value = false
  void loadTodos()
}, { immediate: true })

function resetInlineForm(): void {
  inlineTitle.value = ''
  inlineChainIndex.value = '0'
  inlineAssigneeId.value = userStore?.userInfo?.id !== undefined ? String(userStore.userInfo.id) : ''
  const dueParts = defaultCollaborationDueParts()
  inlineDueDate.value = dueParts.date
  inlineDueTimeSlot.value = dueParts.timeSlot
}

function toggleInlineCreate(): void {
  if (inlineCreateOpen.value) {
    inlineCreateOpen.value = false
    return
  }
  resetInlineForm()
  inlineCreateOpen.value = true
}

function openMobileCreate(): void {
  dialogMode.value = 'create'
  editingTask.value = null
  dialogOpen.value = true
}

function openEditTask(task: FollowUpTaskItem): void {
  dialogMode.value = 'edit'
  editingTask.value = task
  dialogOpen.value = true
}

async function submitInlineCreate(): Promise<void> {
  const cleanTitle = inlineTitle.value.trim()
  if (!cleanTitle) {
    toast.warning('请填写待办内容')
    return
  }
  if (!inlineDueDate.value) {
    toast.warning('请选择截止时间')
    return
  }
  const assignee = inlineAssigneeId.value || (userStore?.userInfo?.id !== undefined ? String(userStore.userInfo.id) : '')
  if (!assignee) {
    toast.warning('请选择执行人')
    return
  }
  const target = activeInlineEntity.value
  inlineSubmitting.value = true
  try {
    await followUpTaskApi.createCollaborationTodo({
      title: cleanTitle,
      due_at: combineDueDateAndTime(inlineDueDate.value, inlineDueTimeSlot.value),
      assignee_id: assignee,
      linked_entity_type: target.entityType,
      linked_entity_id: target.entityId,
    })
    const isSelf = userStore?.userInfo?.id !== undefined && String(userStore.userInfo.id) === assignee
    toast.success(isSelf ? '协作待办已创建' : '协作待办已派发，将通过飞书通知同事')
    inlineCreateOpen.value = false
    resetInlineForm()
    await loadTodos()
    if (confirmationStore) void confirmationStore.fetchUrgentSummary().catch(() => undefined)
    emit('changed')
  } catch (error: unknown) {
    handleApiError(error, '创建协作待办失败')
  } finally {
    inlineSubmitting.value = false
  }
}

async function handleCompleteTask(task: FollowUpTaskItem): Promise<void> {
  if (task.status !== 'OPEN' || task.can_operate === false || completingIds.value.has(task.public_id)) return
  completingIds.value = new Set(completingIds.value).add(task.public_id)
  try {
    await followUpTaskApi.transition(task.public_id, {
      action: 'complete',
      reason: 'detail_sheet_checkbox_complete',
    })
    toast.success('协作待办已完成')
    await loadTodos()
    if (confirmationStore) void confirmationStore.fetchUrgentSummary().catch(() => undefined)
    emit('changed')
  } catch (error: unknown) {
    handleApiError(error, '完成协作待办失败')
  } finally {
    const next = new Set(completingIds.value)
    next.delete(task.public_id)
    completingIds.value = next
  }
}

async function handleCancelTask(task: FollowUpTaskItem): Promise<void> {
  const confirmed = await confirmDialog('确认关闭这条协作待办吗？关闭后将停止后续逾期提醒。', '关闭待办')
  if (!confirmed) return
  completingIds.value = new Set(completingIds.value).add(task.public_id)
  try {
    await followUpTaskApi.transition(task.public_id, {
      action: 'cancel',
      reason: 'detail_sheet_cancel',
    })
    toast.success('协作待办已关闭')
    await loadTodos()
    if (confirmationStore) void confirmationStore.fetchUrgentSummary().catch(() => undefined)
    emit('changed')
  } catch (error: unknown) {
    handleApiError(error, '关闭协作待办失败')
  } finally {
    const next = new Set(completingIds.value)
    next.delete(task.public_id)
    completingIds.value = next
  }
}

async function handleDialogSaved(): Promise<void> {
  await loadTodos()
  emit('changed')
}

function dueToneClass(tone: string): string {
  if (tone === 'overdue') return 'text-tone-danger font-medium'
  if (tone === 'today' || tone === 'soon') return 'text-tone-warning font-medium'
  return 'text-muted-foreground'
}

function chainLinkedMeta(item: FollowUpTaskItem): string | null {
  const linked = item.linked_entity
  if (!isJourneyChainMode.value || linked === null || linked === undefined || !linked.can_view) return null
  if (linked.entity_type === 'DEAL_JOURNEY') return null
  const num = linked.number?.trim() ?? ''
  if (num !== '' && !/^(djy|opp|cus|pp)_/.test(num)) return num
  const title = linked.title?.trim() ?? ''
  return title !== '' ? title : null
}

defineExpose({
  refresh: loadTodos,
  openMobileCreate,
})
</script>

<template>
  <!-- 移动端卡片形态（严格对齐设计稿图 3：卡片头无重复 +，显示「由顶栏 + 新建」） -->
  <section
    v-if="isMobile"
    class="rounded-xl border border-border bg-card p-3.5"
    data-testid="entity-collaboration-todos-mobile"
  >
    <div class="mb-2.5 flex items-center justify-between gap-2">
      <h3 class="text-sm font-semibold text-foreground">
        {{ resolvedTitle }} ({{ openItems.length }})
      </h3>
      <span v-if="!readonly" class="text-caption text-muted-foreground">
        由顶栏 + 新建
      </span>
    </div>

    <div v-if="loading && items.length === 0" class="py-3 text-center text-xs text-muted-foreground">
      正在加载协作待办…
    </div>

    <div
      v-else-if="visibleItems.length === 0"
      class="rounded-lg bg-muted/40 px-3 py-3 text-center text-xs text-muted-foreground"
    >
      暂无协作待办{{ readonly ? '' : '，点击右上角 + 新建' }}
    </div>

    <ul v-else class="divide-y divide-border/60">
      <li
        v-for="item in visibleItems"
        :key="item.public_id"
        class="flex items-start gap-2.5 py-2 first:pt-0 last:pb-0"
        :data-testid="`entity-todo-row-${item.public_id}`"
      >
        <button
          type="button"
          class="-ml-1.5 flex h-touch-target min-w-touch-target shrink-0 items-center justify-center rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          :disabled="item.status !== 'OPEN' || item.can_operate === false || completingIds.has(item.public_id)"
          :aria-label="item.status === 'OPEN' ? `勾选完成：${item.title}` : item.title"
          :data-testid="`entity-todo-check-${item.public_id}`"
          @click="handleCompleteTask(item)"
        >
          <span
            class="flex size-5 items-center justify-center rounded-full border transition-colors"
            :class="item.status === 'COMPLETED'
              ? 'border-tone-success bg-tone-success text-primary-foreground'
              : 'border-border bg-background hover:border-foreground'"
          >
            <Check v-if="item.status === 'COMPLETED'" class="size-3.5" aria-hidden="true" />
          </span>
        </button>

        <div class="min-w-0 flex-1 pt-2">
          <div class="flex flex-wrap items-center gap-1.5">
            <span
              v-if="isJourneyChainMode && item.linked_entity"
              class="rounded bg-muted px-1.5 py-0.5 text-caption font-medium text-muted-foreground"
            >
              {{ item.linked_entity.entity_type_label }}
            </span>
            <span
              class="text-sm font-medium leading-snug text-foreground"
              :class="item.status !== 'OPEN' ? 'line-through text-muted-foreground' : ''"
            >
              {{ item.title }}
            </span>
          </div>
          <div class="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted-foreground">
            <span>{{ item.owner_info?.name || '未指派' }}</span>
            <span aria-hidden="true">·</span>
            <span
              class="tabular-nums"
              :class="dueToneClass(formatRelativeTodoDue(item.due_at, item.status).tone)"
            >
              {{ formatRelativeTodoDue(item.due_at, item.status).label }}
            </span>
            <span
              v-if="item.linked_entity?.entity_status_warning"
              class="inline-flex items-center gap-1 rounded bg-tone-warning/10 px-1.5 py-0.5 text-caption text-tone-warning"
            >
              <AlertTriangle class="size-3" aria-hidden="true" />
              {{ item.linked_entity.entity_status_warning }}
            </span>
          </div>
        </div>
      </li>
    </ul>

    <div v-if="closedItems.length > 0" class="mt-2 pt-2 border-t border-border/60">
      <button
        type="button"
        class="text-xs text-muted-foreground transition-colors hover:text-foreground"
        @click="showCompleted = !showCompleted"
      >
        {{ showCompleted ? '隐藏已收口待办' : `查看已收口（${closedItems.length}）` }}
      </button>
    </div>

    <CollaborationTodoCreateDialog
      v-model:open="dialogOpen"
      :mode="dialogMode"
      :task="editingTask"
      :locked-entity="lockedEntityForDialog"
      :entity-options="isJourneyChainMode ? availableChainOptions : []"
      elevated
      @saved="handleDialogSaved"
    />
  </section>

  <!-- 桌面端纸面 DetailGroup 形态（严格对齐设计稿图 2） -->
  <DetailGroup
    v-else
    :title="resolvedTitle"
    :icon="CheckSquare"
    tone="brand"
    :count="openItems.length"
    data-testid="entity-collaboration-todos-desktop"
  >
    <template v-if="!readonly" #action>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        class="h-8 gap-1 px-2 text-xs text-brand hover:bg-brand/10 hover:text-brand"
        data-testid="entity-todo-inline-toggle"
        @click="toggleInlineCreate"
      >
        <Plus class="size-3.5" aria-hidden="true" />
        {{ inlineCreateOpen ? '收起' : '新建待办' }}
      </Button>
    </template>

    <!-- 原地展开紧凑录入区 (T4) -->
    <div
      v-if="inlineCreateOpen"
      class="mb-3 rounded-xl border border-brand/40 bg-card p-3 shadow-1"
      data-testid="entity-todo-inline-form"
    >
      <input
        v-model="inlineTitle"
        type="text"
        placeholder="输入待办事项，按回车或点击保存…"
        class="w-full border-0 bg-transparent p-0 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-0"
        data-testid="entity-todo-inline-input"
        @keydown.enter.prevent="submitInlineCreate"
      />

      <div class="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-border/60 pt-2.5">
        <div class="flex flex-wrap items-center gap-2">
          <!-- 业务旅程模式：挂靠单据切换（仅列出当前用户有权查看的链上单据） -->
          <Select
            v-if="isJourneyChainMode && availableChainOptions.length > 1"
            v-model="inlineChainIndex"
          >
            <SelectTrigger class="h-8 w-auto min-w-36 max-w-52 bg-muted/60 px-2.5 text-xs">
              <SelectValue placeholder="选择挂靠单据" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem
                v-for="(opt, idx) in availableChainOptions"
                :key="`${opt.entityType}:${opt.entityId}`"
                :value="String(idx)"
              >
                挂靠：{{ opt.typeLabel }} {{ opt.label }}
              </SelectItem>
            </SelectContent>
          </Select>

          <!-- 跨角色权限防死链选人器 -->
          <AssigneePicker
            v-model="inlineAssigneeId"
            :entity-type="activeInlineEntity.entityType"
            :entity-id="activeInlineEntity.entityId"
            compact
            prefix-label="指派："
          />

          <!-- 紧凑截止日期 + 时刻选择（Q3=A 默认今天/明天 18:00） -->
          <Popover v-model:open="inlineDatePopoverOpen">
            <PopoverTrigger as-child>
              <Button
                type="button"
                variant="outline"
                size="sm"
                class="h-8 gap-1.5 px-2.5 text-xs font-normal tabular-nums"
                data-testid="entity-todo-inline-due-trigger"
              >
                <CalendarClock class="size-3.5 text-muted-foreground" aria-hidden="true" />
                {{ inlineDueSummary }}
              </Button>
            </PopoverTrigger>
            <PopoverContent align="start" class="w-popover-sm p-3">
              <div class="flex flex-col gap-2.5">
                <div class="text-xs font-medium text-foreground">截止日期</div>
                <DatePicker v-model="inlineDueDate" placeholder="选择日期" />
                <div class="text-xs font-medium text-foreground">截止时刻</div>
                <Select v-model="inlineDueTimeSlot">
                  <SelectTrigger class="h-8 text-xs">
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
                <Button type="button" size="sm" class="h-8 text-xs" @click="inlineDatePopoverOpen = false">
                  确定
                </Button>
              </div>
            </PopoverContent>
          </Popover>
        </div>

        <Button
          type="button"
          size="sm"
          class="h-8 rounded-full px-4 text-xs"
          :disabled="inlineSubmitting || !inlineTitle.trim()"
          data-testid="entity-todo-inline-save"
          @click="submitInlineCreate"
        >
          {{ inlineSubmitting ? '保存中…' : '保存' }}
        </Button>
      </div>
    </div>

    <!-- 任务列表 -->
    <div v-if="loading && items.length === 0" class="py-4 text-xs text-muted-foreground">
      正在加载协作待办…
    </div>

    <div
      v-else-if="visibleItems.length === 0"
      class="rounded-lg border border-dashed border-border/80 px-3 py-4 text-center text-xs text-muted-foreground"
    >
      暂无协作待办{{ readonly ? '' : '，点击右上角「+ 新建待办」即可原地创建并指派同事' }}
    </div>

    <ul v-else class="divide-y divide-border/60">
      <li
        v-for="item in visibleItems"
        :key="item.public_id"
        class="group flex items-start gap-2.5 py-2.5 first:pt-1"
        :data-testid="`entity-todo-row-${item.public_id}`"
      >
        <button
          type="button"
          class="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full border transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          :class="item.status === 'COMPLETED'
            ? 'border-tone-success bg-tone-success text-primary-foreground'
            : item.can_operate === false
              ? 'cursor-not-allowed border-border/60 bg-muted/40'
              : 'border-border bg-background hover:border-foreground'"
          :disabled="item.status !== 'OPEN' || item.can_operate === false || completingIds.has(item.public_id)"
          :aria-label="item.status === 'OPEN' ? `勾选完成：${item.title}` : item.title"
          :data-testid="`entity-todo-check-${item.public_id}`"
          @click="handleCompleteTask(item)"
        >
          <Check v-if="item.status === 'COMPLETED'" class="size-3" aria-hidden="true" />
        </button>

        <div class="min-w-0 flex-1">
          <div class="flex flex-wrap items-center gap-1.5">
            <span
              v-if="isJourneyChainMode && item.linked_entity"
              class="rounded border border-border bg-muted/60 px-1.5 py-0.5 text-caption font-medium text-muted-foreground"
            >
              {{ item.linked_entity.entity_type_label }}
            </span>
            <span
              class="text-sm font-medium leading-snug text-foreground"
              :class="item.status !== 'OPEN' ? 'line-through text-muted-foreground' : ''"
            >
              {{ item.title }}
            </span>
          </div>

          <div class="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted-foreground">
            <span>{{ item.owner_info?.name || '未指派' }}</span>
            <span aria-hidden="true">·</span>
            <span
              class="tabular-nums"
              :class="dueToneClass(formatRelativeTodoDue(item.due_at, item.status).tone)"
            >
              {{ formatRelativeTodoDue(item.due_at, item.status).label }}
            </span>
            <template v-if="chainLinkedMeta(item)">
              <span aria-hidden="true">·</span>
              <span class="tabular-nums">{{ chainLinkedMeta(item) }}</span>
            </template>
            <span
              v-if="item.linked_entity?.entity_status_warning"
              class="inline-flex items-center gap-1 rounded bg-tone-warning/10 px-1.5 py-0.5 text-caption text-tone-warning"
            >
              <AlertTriangle class="size-3" aria-hidden="true" />
              {{ item.linked_entity.entity_status_warning }}
            </span>
          </div>
        </div>

        <DropdownMenu v-if="item.status === 'OPEN' && item.can_operate !== false && !readonly">
          <DropdownMenuTrigger as-child>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              class="h-8 w-8 p-0 text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100 focus-visible:opacity-100"
              aria-label="待办更多操作"
            >
              <MoreHorizontal class="size-4" aria-hidden="true" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" class="min-w-menu">
            <DropdownMenuItem @click="openEditTask(item)">
              <Pencil class="size-3.5" aria-hidden="true" />
              编辑 / 改派执行人
            </DropdownMenuItem>
            <DropdownMenuItem class="text-tone-danger focus:text-tone-danger" @click="handleCancelTask(item)">
              <XCircle class="size-3.5" aria-hidden="true" />
              关闭待办
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </li>
    </ul>

    <div v-if="closedItems.length > 0" class="mt-2 flex justify-start">
      <button
        type="button"
        class="text-xs text-muted-foreground transition-colors hover:text-foreground"
        @click="showCompleted = !showCompleted"
      >
        {{ showCompleted ? '隐藏已收口待办' : `展开已收口待办（${closedItems.length}）` }}
      </button>
    </div>

    <div
      v-if="showGuardrailNote"
      class="mt-3 flex items-center gap-2 rounded-lg bg-muted/60 px-3 py-2 text-caption text-muted-foreground"
      data-testid="journey-todo-guardrail-note"
    >
      <Info class="size-3.5 shrink-0" aria-hidden="true" />
      <span>协作待办按权限防死链、勾选完成不绕过审批改状态、不写入正式客户跟进记录。</span>
    </div>

    <CollaborationTodoCreateDialog
      v-model:open="dialogOpen"
      :mode="dialogMode"
      :task="editingTask"
      :locked-entity="lockedEntityForDialog"
      :entity-options="isJourneyChainMode ? availableChainOptions : []"
      elevated
      @saved="handleDialogSaved"
    />
  </DetailGroup>
</template>
