<script setup lang="ts">
/**
 * 顶部单行可展开「统一待办汇总条」（合并客户跟进下一步与跨角色协作任务）。
 *
 * - 默认收起为单行汇总，不遮挡动态流首屏。
 * - 勾选复选框遵循 Q3=A：发射 request-complete，由宿主打开双路径完成弹窗 TodoCompleteDialog。
 * - 严格守住跨角色防泄密：linked_entity.can_view === false 时仅显示脱敏来源提示，绝不露合同编号/金额/条款。
 * - 业务类型标签严格中性灰，零左侧彩边。
 */
import { computed, ref, watch } from 'vue'
import { getActivePinia } from 'pinia'
import {
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  ListTodo,
  MoreHorizontal,
  Pencil,
  XCircle,
} from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import {
  followUpTaskApi,
  type FollowUpTaskItem,
} from '@/api/followUpTask'
import { useFollowUpConfirmationStore } from '@/stores/followUpConfirmation'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { handleApiError } from '@/utils/errorHandler'
import { confirmDialog } from '@/utils/confirmDialog'
import CollaborationTodoCreateDialog from '@/components/todo/CollaborationTodoCreateDialog.vue'
import {
  formatRelativeTodoDue,
  getTodoBusinessTypeLabel,
  isTaskEditable,
} from '@/components/todo/todoUtils'
import { avatarInitialForName, avatarToneForUser } from '@/components/discussions/discussionFormat'

interface Props {
  mode?: 'customer' | 'journey'
  customerId: string
  journeyId?: string | null
  readonly?: boolean
  elevated?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  mode: 'customer',
  journeyId: null,
  readonly: false,
  elevated: false,
})

const emit = defineEmits<{
  'count-change': [payload: { openCount: number; overdueCount: number }]
  changed: []
  'request-complete': [task: FollowUpTaskItem]
}>()

const isMobile = useMobileViewport()
const hasPinia = getActivePinia() !== undefined
const confirmationStore = hasPinia ? useFollowUpConfirmationStore() : null

const loading = ref(false)
const items = ref<FollowUpTaskItem[]>([])
const expanded = ref(false)
const busyIds = ref<Set<string>>(new Set())

// Edit dialog state
const editDialogOpen = ref(false)
const editingTask = ref<FollowUpTaskItem | null>(null)

const openItems = computed(() => items.value.filter((item) => item.status === 'OPEN'))

const overdueCount = computed(() =>
  openItems.value.filter((item) => formatRelativeTodoDue(item.due_at, item.status).tone === 'overdue').length,
)

const todayCount = computed(() =>
  openItems.value.filter((item) => formatRelativeTodoDue(item.due_at, item.status).tone === 'today').length,
)

const businessTypeBreakdownText = computed(() => {
  if (openItems.value.length === 0) return ''
  const counts: Record<string, number> = {}
  const order: string[] = []
  for (const item of openItems.value) {
    const label = (item.business_type_label?.trim() ?? '') !== ''
      ? (item.business_type_label?.trim() ?? '')
      : getTodoBusinessTypeLabel(item.business_type)
    const prev = counts[label]
    if (prev === undefined) {
      counts[label] = 1
      order.push(label)
    } else {
      counts[label] = prev + 1
    }
  }
  const top = order.slice(0, 3).map((label) => `${label} ${counts[label] ?? 0}`)
  const suffix = order.length > 3 ? ' 等' : ''
  return `含${top.join('、')}${suffix}`
})

const queryKey = computed(() => {
  if (props.mode === 'journey') {
    const jid = (props.journeyId ?? '').trim()
    return jid !== '' ? `journey:${jid}` : ''
  }
  const cid = props.customerId.trim()
  return cid !== '' ? `customer:${cid}` : ''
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
    const response = await followUpTaskApi.list(
      props.mode === 'journey' && props.journeyId !== null && props.journeyId !== ''
        ? {
            journey_chain_id: props.journeyId,
            status: 'open',
            task_kind: 'all',
            limit: 30,
          }
        : {
            status: 'open',
            owner_scope: 'customer',
            customer_id: props.customerId,
            task_kind: 'all',
            limit: 30,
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

watch(
  queryKey,
  () => {
    expanded.value = false
    void loadTodos()
  },
  { immediate: true },
)

function handleCheckboxTrigger(task: FollowUpTaskItem): void {
  if (props.readonly || task.status !== 'OPEN' || task.can_operate === false || busyIds.value.has(task.public_id)) {
    return
  }
  emit('request-complete', task)
}

function openEditTask(task: FollowUpTaskItem): void {
  if (props.readonly || !isTaskEditable(task)) return
  editingTask.value = task
  editDialogOpen.value = true
}

async function handleCancelTask(task: FollowUpTaskItem): Promise<void> {
  const confirmed = await confirmDialog('确认关闭这条待办吗？关闭后将停止后续逾期提醒。', '关闭待办')
  if (!confirmed) return
  busyIds.value = new Set(busyIds.value).add(task.public_id)
  try {
    await followUpTaskApi.transition(task.public_id, {
      action: 'cancel',
      reason: 'timeline_pinned_cancel',
    })
    toast.success('待办已关闭')
    await loadTodos()
    if (confirmationStore) void confirmationStore.fetchUrgentSummary().catch(() => undefined)
    emit('changed')
  } catch (error: unknown) {
    handleApiError(error, '关闭待办失败')
  } finally {
    const next = new Set(busyIds.value)
    next.delete(task.public_id)
    busyIds.value = next
  }
}

async function handleEditSaved(): Promise<void> {
  await loadTodos()
  if (confirmationStore) void confirmationStore.fetchUrgentSummary().catch(() => undefined)
  emit('changed')
}

function businessTypeLabelFor(item: FollowUpTaskItem): string {
  const raw = item.business_type_label?.trim() ?? ''
  return raw !== '' ? raw : getTodoBusinessTypeLabel(item.business_type)
}

function maskedSourceLabel(item: FollowUpTaskItem): string | null {
  const linked = item.linked_entity
  if (linked === null || linked === undefined || linked.can_view) return null
  const typeLabel = linked.entity_type_label || '单据'
  return `来自${typeLabel} · 已脱敏`
}

function dueToneClass(tone: string): string {
  if (tone === 'overdue') return 'tone-surface rounded-full px-2 py-0.5 text-caption font-medium'
  if (tone === 'today' || tone === 'soon') return 'tone-surface rounded-full px-2 py-0.5 text-caption font-medium'
  return 'text-caption text-muted-foreground'
}

function dueDataTone(tone: string): 'danger' | 'warning' | undefined {
  if (tone === 'overdue') return 'danger'
  if (tone === 'today' || tone === 'soon') return 'warning'
  return undefined
}

defineExpose({
  refresh: loadTodos,
})
</script>

<template>
  <section
    v-if="openItems.length > 0"
    :aria-busy="loading"
    class="overflow-hidden rounded-xl border border-hairline bg-card max-md:rounded-[var(--mobile-card-radius)] max-md:border-0 max-md:shadow-1"
    data-testid="timeline-pinned-todos"
  >
    <!-- 单行待办汇总条（默认收起，点击整行可展开/收起） -->
    <div
      role="button"
      tabindex="0"
      :aria-expanded="expanded"
      class="flex min-h-11 w-full cursor-pointer flex-wrap items-center justify-between gap-2 px-3.5 py-2 transition-colors hover:bg-muted/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      data-testid="timeline-pinned-todos-header"
      @click="expanded = !expanded"
      @keydown.enter.prevent="expanded = !expanded"
      @keydown.space.prevent="expanded = !expanded"
    >
      <div class="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-1">
        <ListTodo class="size-icon-sm shrink-0 text-muted-foreground" aria-hidden="true" />
        <span
          class="text-body font-semibold tabular-nums text-foreground"
          data-testid="timeline-pinned-todos-open-badge"
        >
          {{ openItems.length }} 项未完成待办
        </span>

        <span
          v-if="overdueCount > 0"
          class="tone-surface inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-caption font-medium tabular-nums"
          data-tone="danger"
          data-testid="timeline-pinned-todos-overdue-badge"
        >
          <span class="size-1.5 rounded-full bg-current" aria-hidden="true" />
          {{ overdueCount }} 项逾期
        </span>

        <span
          v-if="todayCount > 0"
          class="tone-surface inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-caption font-medium tabular-nums"
          data-tone="warning"
          data-testid="timeline-pinned-todos-today-badge"
        >
          <span class="size-1.5 rounded-full bg-current" aria-hidden="true" />
          今日 {{ todayCount }}
        </span>

        <span
          v-if="!isMobile && businessTypeBreakdownText !== ''"
          class="min-w-0 truncate text-caption text-muted-foreground"
          data-testid="timeline-pinned-todos-breakdown"
        >
          · {{ businessTypeBreakdownText }}
        </span>
      </div>

      <button
        type="button"
        class="inline-flex shrink-0 cursor-pointer items-center gap-1 border-0 bg-transparent px-1 py-1 text-caption font-medium text-brand transition-colors hover:text-foreground max-md:min-h-[44px]"
        :aria-expanded="expanded"
        data-testid="timeline-pinned-todos-collapse"
        @click.stop="expanded = !expanded"
      >
        <span>{{ expanded ? '收起' : '展开全部' }}</span>
        <ChevronUp v-if="expanded" class="size-icon-xs" aria-hidden="true" />
        <ChevronDown v-else class="size-icon-xs" aria-hidden="true" />
      </button>
    </div>

    <!-- 展开态：统一单轨待办行 -->
    <div v-if="expanded" class="border-t border-hairline bg-card">
      <ul class="m-0 list-none divide-y divide-border/60 p-0">
        <li
          v-for="item in openItems"
          :key="item.public_id"
          class="group flex items-center gap-2.5 px-3.5 py-2.5 transition-colors hover:bg-muted/30"
          :data-testid="`timeline-pinned-todo-row-${item.public_id}`"
        >
          <label
            :for="`timeline-pinned-todo-${item.public_id}`"
            class="-ml-2 inline-flex min-h-[44px] min-w-[44px] shrink-0 items-center justify-center sm:ml-0 sm:min-h-0 sm:min-w-0"
            :class="readonly || item.status !== 'OPEN' || item.can_operate === false || busyIds.has(item.public_id) ? 'cursor-not-allowed' : 'cursor-pointer'"
            @click.stop
          >
            <Checkbox
              :id="`timeline-pinned-todo-${item.public_id}`"
              :checked="false"
              :disabled="readonly || item.status !== 'OPEN' || item.can_operate === false || busyIds.has(item.public_id)"
              :aria-label="`完成待办：${item.title}`"
              :data-testid="`timeline-pinned-todo-check-${item.public_id}`"
              @update:checked="handleCheckboxTrigger(item)"
            />
          </label>

          <button
            type="button"
            class="min-w-0 flex-1 cursor-pointer border-0 bg-transparent p-0 text-left text-body font-medium text-foreground transition-colors hover:text-brand disabled:cursor-default disabled:hover:text-foreground"
            :disabled="readonly || !isTaskEditable(item)"
            @click="openEditTask(item)"
          >
            <span class="line-clamp-1 break-words">{{ item.title }}</span>
          </button>

          <div class="flex shrink-0 flex-wrap items-center justify-end gap-1.5">
            <span
              class="inline-flex items-center rounded-md bg-muted px-2 py-0.5 text-caption font-medium text-muted-foreground"
              :data-testid="`timeline-pinned-todo-type-${item.public_id}`"
            >
              {{ businessTypeLabelFor(item) }}
            </span>

            <span
              v-if="maskedSourceLabel(item) !== null"
              class="tone-surface inline-flex items-center rounded-md px-1.5 py-0.5 text-caption font-medium"
              data-tone="warning"
              :data-testid="`timeline-pinned-todo-source-${item.public_id}`"
            >
              {{ maskedSourceLabel(item) }}
            </span>

            <span
              v-if="item.owner_info?.name"
              class="hidden items-center gap-1 text-caption text-muted-foreground sm:inline-flex"
            >
              <span
                class="tone-surface inline-flex size-5 shrink-0 items-center justify-center rounded-full text-caption font-semibold"
                :data-tone="avatarToneForUser(Number(item.owner_id) || 0)"
              >
                {{ avatarInitialForName(item.owner_info.name) }}
              </span>
              <span>{{ item.owner_info.name }}</span>
            </span>

            <span
              class="whitespace-nowrap tabular-nums"
              :class="dueToneClass(formatRelativeTodoDue(item.due_at, item.status).tone)"
              :data-tone="dueDataTone(formatRelativeTodoDue(item.due_at, item.status).tone)"
            >
              {{ formatRelativeTodoDue(item.due_at, item.status).label }}
            </span>

            <span
              v-if="item.linked_entity?.entity_status_warning"
              class="tone-surface inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-caption"
              data-tone="warning"
            >
              <AlertTriangle class="size-icon-xs" aria-hidden="true" />
              {{ item.linked_entity.entity_status_warning }}
            </span>

            <DropdownMenu v-if="item.status === 'OPEN' && item.can_operate !== false && !readonly">
              <DropdownMenuTrigger as-child>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  class="size-control-xs text-muted-foreground sm:opacity-0 sm:transition-opacity sm:group-hover:opacity-100 sm:focus-visible:opacity-100"
                  aria-label="待办更多操作"
                  :data-testid="`timeline-pinned-todo-more-${item.public_id}`"
                >
                  <MoreHorizontal class="size-icon-sm" aria-hidden="true" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" class="min-w-menu">
                <DropdownMenuItem @click="openEditTask(item)">
                  <Pencil class="size-icon-xs" aria-hidden="true" />
                  编辑 / 改派执行人
                </DropdownMenuItem>
                <DropdownMenuItem class="text-tone-danger focus:text-tone-danger" @click="handleCancelTask(item)">
                  <XCircle class="size-icon-xs" aria-hidden="true" />
                  关闭待办
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </li>
      </ul>
    </div>

    <CollaborationTodoCreateDialog
      v-model:open="editDialogOpen"
      mode="edit"
      :task="editingTask"
      :elevated="props.elevated"
      @saved="handleEditSaved"
    />
  </section>
</template>
