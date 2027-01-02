<script setup lang="ts">
/**
 * 顶部单行可展开「统一待办汇总条」（合并客户跟进下一步与跨角色协作任务）。
 *
 * - 默认收起为单行汇总，不遮挡动态流首屏。
 * - 勾选复选框遵循 Q3=A：发射 request-complete，由宿主打开双路径完成弹窗 TodoCompleteDialog。
 * - 严格守住跨角色防泄密：linked_entity.can_view === false 时仅显示脱敏来源提示，绝不露合同编号/金额/条款。
 * - 业务类型标签严格中性灰，零左侧彩边。
 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { getActivePinia } from 'pinia'
import {
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  ListTodo,
  Loader2,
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
  changed: []
  'request-complete': [task: FollowUpTaskItem]
}>()

const isMobile = useMobileViewport()
const hasPinia = getActivePinia() !== undefined
const confirmationStore = hasPinia ? useFollowUpConfirmationStore() : null

const PAGE_SIZE = 30
const MAX_LOCATE_FETCH_PAGES = 4

const loading = ref(false)
const loadingMore = ref(false)
const items = ref<FollowUpTaskItem[]>([])
const totalCount = ref(0)
const serverFetchedCount = ref(0)
const serverOverdueCount = ref<number | null>(null)
const serverTodayCount = ref<number | null>(null)
const expanded = ref(false)
const busyIds = ref<Set<string>>(new Set())
const highlightedTodoId = ref<string | null>(null)
const containerRef = ref<HTMLElement | null>(null)
let highlightTimer: ReturnType<typeof setTimeout> | null = null

// Edit dialog state
const editDialogOpen = ref(false)
const editingTask = ref<FollowUpTaskItem | null>(null)

const openItems = computed(() => items.value.filter((item) => item.status === 'OPEN'))
const displayOpenCount = computed(() => Math.max(totalCount.value, openItems.value.length))
const remainingCount = computed(() => Math.max(0, totalCount.value - serverFetchedCount.value))
const hasMore = computed(() => remainingCount.value > 0)

const clientOverdueCount = computed(() =>
  openItems.value.filter((item) => formatRelativeTodoDue(item).tone === 'overdue').length,
)

const clientTodayCount = computed(() =>
  openItems.value.filter((item) => formatRelativeTodoDue(item).tone === 'today').length,
)

const overdueCount = computed(() => serverOverdueCount.value ?? clientOverdueCount.value)
const todayCount = computed(() => serverTodayCount.value ?? clientTodayCount.value)

const businessTypeBreakdownText = computed(() => {
  // 只统计得到已加载的行；没加载完就写分类构成，会和前面的全量总数对不上
  if (openItems.value.length === 0 || hasMore.value) return ''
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
  // 只有一种类型时，分类数就是前面的总数，不再写第二遍
  if (order.length < 2) return ''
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
let activeLoadPromise: Promise<void> | null = null

function buildListParams(skip: number): Parameters<typeof followUpTaskApi.list>[0] {
  return props.mode === 'journey' && props.journeyId !== null && props.journeyId !== ''
    ? {
        journey_chain_id: props.journeyId,
        status: 'open',
        task_kind: 'all',
        skip,
        limit: PAGE_SIZE,
      }
    : {
        status: 'open',
        owner_scope: 'customer',
        customer_id: props.customerId,
        task_kind: 'all',
        skip,
        limit: PAGE_SIZE,
      }
}

function applyDueBucketCounts(response: { overdue_count?: number | null; due_today_count?: number | null }): void {
  serverOverdueCount.value = typeof response.overdue_count === 'number' ? response.overdue_count : null
  serverTodayCount.value = typeof response.due_today_count === 'number' ? response.due_today_count : null
}

async function loadTodos(): Promise<void> {
  if (!queryKey.value) {
    items.value = []
    totalCount.value = 0
    serverFetchedCount.value = 0
    serverOverdueCount.value = null
    serverTodayCount.value = null
    return
  }
  const currentSeq = ++fetchSeq
  loading.value = true
  // 重新拉取会让未返回的「加载更多」作废，它的 finally 不再复位，这里先收掉
  loadingMore.value = false
  const task = (async (): Promise<void> => {
    try {
      const response = await followUpTaskApi.list(buildListParams(0))
      if (currentSeq !== fetchSeq) return
      items.value = response.items
      serverFetchedCount.value = response.items.length
      totalCount.value = typeof response.total === 'number' ? response.total : response.items.length
      applyDueBucketCounts(response)
    } catch {
      if (currentSeq === fetchSeq) {
        items.value = []
        totalCount.value = 0
        serverFetchedCount.value = 0
        serverOverdueCount.value = null
        serverTodayCount.value = null
      }
    } finally {
      if (currentSeq === fetchSeq) {
        loading.value = false
      }
    }
  })()
  activeLoadPromise = task
  try {
    await task
  } finally {
    if (activeLoadPromise === task) {
      activeLoadPromise = null
    }
  }
}

async function loadMoreTodos(): Promise<boolean> {
  if (!queryKey.value || loading.value || loadingMore.value || !hasMore.value) return false
  const currentSeq = fetchSeq
  loadingMore.value = true
  try {
    const response = await followUpTaskApi.list(buildListParams(serverFetchedCount.value))
    if (currentSeq !== fetchSeq) return false
    serverFetchedCount.value += response.items.length
    const seen = new Set(items.value.map((item) => item.public_id))
    const appended = response.items.filter((item) => !seen.has(item.public_id))
    if (appended.length > 0) {
      items.value = [...items.value, ...appended]
    }
    if (typeof response.total === 'number') {
      totalCount.value = response.total
    }
    applyDueBucketCounts(response)
    return response.items.length > 0
  } catch {
    return false
  } finally {
    if (currentSeq === fetchSeq) {
      loadingMore.value = false
    }
  }
}

function triggerTodoHighlight(publicId: string): void {
  if (highlightTimer !== null) {
    clearTimeout(highlightTimer)
    highlightTimer = null
  }
  highlightedTodoId.value = publicId
  highlightTimer = setTimeout(() => {
    highlightedTodoId.value = null
    highlightTimer = null
  }, 2500)
}

async function locateTodo(publicId: string): Promise<void> {
  if (publicId.trim() === '') return
  expanded.value = true
  if (activeLoadPromise !== null) {
    await activeLoadPromise
  }
  if (!openItems.value.some((item) => item.public_id === publicId)) {
    let fetchedPages = 0
    while (
      hasMore.value
      && fetchedPages < MAX_LOCATE_FETCH_PAGES
      && !openItems.value.some((item) => item.public_id === publicId)
    ) {
      const appended = await loadMoreTodos()
      fetchedPages += 1
      if (!appended) break
    }
    if (!openItems.value.some((item) => item.public_id === publicId)) {
      try {
        const detail = await followUpTaskApi.getDetail(publicId)
        if (detail.status === 'OPEN' && !items.value.some((item) => item.public_id === detail.public_id)) {
          items.value = [detail, ...items.value]
        }
      } catch {
        // 查不到详情按「没找到」处理，由下方统一提示
      }
    }
  }
  await nextTick()
  const targetEl = containerRef.value?.querySelector<HTMLElement>(
    `[data-testid="timeline-pinned-todo-row-${publicId}"]`,
  )
  if (targetEl) {
    targetEl.scrollIntoView({ behavior: 'smooth', block: 'center' })
    triggerTodoHighlight(publicId)
  } else {
    containerRef.value?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
    toast.info('没有找到这条未完成待办，可能已处理，请刷新后查看')
  }
}

onBeforeUnmount(() => {
  if (highlightTimer !== null) {
    clearTimeout(highlightTimer)
    highlightTimer = null
  }
})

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
  locateTodo,
})
</script>

<template>
  <section
    v-if="displayOpenCount > 0"
    ref="containerRef"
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
          {{ displayOpenCount }} 项未完成待办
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
          :class="highlightedTodoId === item.public_id ? 'bg-brand/10 ring-1 ring-inset ring-brand/40' : ''"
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
              :class="dueToneClass(formatRelativeTodoDue(item).tone)"
              :data-tone="dueDataTone(formatRelativeTodoDue(item).tone)"
            >
              {{ formatRelativeTodoDue(item).label }}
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
      <div
        v-if="hasMore"
        class="flex items-center justify-center border-t border-border/60 px-3.5 py-2"
      >
        <Button
          type="button"
          variant="ghost"
          size="sm"
          class="h-control-xs gap-1 text-caption text-brand"
          :disabled="loadingMore"
          data-testid="timeline-pinned-todos-load-more"
          @click="void loadMoreTodos()"
        >
          <Loader2 v-if="loadingMore" class="size-3.5 animate-spin" aria-hidden="true" />
          <span>加载更多（剩余 {{ remainingCount }} 项）</span>
        </Button>
      </div>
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
