<script setup lang="ts">
/**
 * 顶部固定可折叠「协作待办」区（客户动态 & 业务旅程动态双锚点共用）。
 *
 * - 客户模式拉全客户协作待办（owner_scope=customer）；旅程模式拉旅程链协作待办（journey_chain_id）。
 * - 严格守住跨角色防泄密：linked_entity.can_view === false 时仅显示脱敏来源胶囊，绝不露合同编号/金额/条款。
 * - 勾选完成仅推进协作待办状态，绝不生成客户跟进记录。
 */
import { computed, ref, watch } from 'vue'
import { getActivePinia } from 'pinia'
import {
  AlertTriangle,
  CheckSquare,
  ChevronDown,
  ChevronUp,
  MoreHorizontal,
  Pencil,
  XCircle,
} from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { Badge } from '@/components/ui/badge'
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
} from '@/components/todo/todoUtils'
import { avatarInitialForName, avatarToneForUser } from '@/components/discussions/discussionFormat'

interface Props {
  mode: 'customer' | 'journey'
  customerId: string
  journeyId?: string | null
  readonly?: boolean
  elevated?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  journeyId: null,
  readonly: false,
  elevated: false,
})

const emit = defineEmits<{
  'count-change': [payload: { openCount: number; overdueCount: number }]
  changed: []
}>()

const isMobile = useMobileViewport()
const hasPinia = getActivePinia() !== undefined
const confirmationStore = hasPinia ? useFollowUpConfirmationStore() : null

const loading = ref(false)
const items = ref<FollowUpTaskItem[]>([])
const collapsed = ref(false)
const showCompleted = ref(false)
const completingIds = ref<Set<string>>(new Set())

// Edit dialog state
const editDialogOpen = ref(false)
const editingTask = ref<FollowUpTaskItem | null>(null)

const openItems = computed(() => items.value.filter((item) => item.status === 'OPEN'))
const closedItems = computed(() => items.value.filter((item) => item.status !== 'OPEN'))
const visibleItems = computed(() => (showCompleted.value ? items.value : openItems.value))

const overdueCount = computed(() =>
  openItems.value.filter((item) => formatRelativeTodoDue(item.due_at, item.status).tone === 'overdue').length,
)

const sectionTitle = computed(() => (props.mode === 'journey' ? '本旅程协作待办' : '协作待办'))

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
            status: 'all',
            task_kind: 'collaboration',
            limit: 100,
          }
        : {
            owner_scope: 'customer',
            customer_id: props.customerId,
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

watch(
  queryKey,
  () => {
    collapsed.value = false
    showCompleted.value = false
    void loadTodos()
  },
  { immediate: true },
)

async function handleCompleteTask(task: FollowUpTaskItem): Promise<void> {
  if (task.status !== 'OPEN' || task.can_operate === false || completingIds.value.has(task.public_id)) return
  completingIds.value = new Set(completingIds.value).add(task.public_id)
  try {
    await followUpTaskApi.transition(task.public_id, {
      action: 'complete',
      reason: 'timeline_pinned_checkbox_complete',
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

function openEditTask(task: FollowUpTaskItem): void {
  editingTask.value = task
  editDialogOpen.value = true
}

async function handleCancelTask(task: FollowUpTaskItem): Promise<void> {
  const confirmed = await confirmDialog('确认关闭这条协作待办吗？关闭后将停止后续逾期提醒。', '关闭待办')
  if (!confirmed) return
  completingIds.value = new Set(completingIds.value).add(task.public_id)
  try {
    await followUpTaskApi.transition(task.public_id, {
      action: 'cancel',
      reason: 'timeline_pinned_cancel',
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

async function handleEditSaved(): Promise<void> {
  await loadTodos()
  emit('changed')
}

interface SourcePill {
  label: string
  tone: 'brand' | 'warning' | 'neutral'
}

function sourcePillForItem(item: FollowUpTaskItem): SourcePill | null {
  const linked = item.linked_entity
  if (linked === null || linked === undefined) return null

  // 跨角色严格脱敏：无权查看原单据时绝不暴露编号、标题、金额或条款
  if (!linked.can_view) {
    const typeLabel = linked.entity_type_label || '单据'
    return {
      label: `来自${typeLabel} · 已脱敏`,
      tone: 'warning',
    }
  }

  if (linked.entity_type === 'CUSTOMER') {
    return { label: '本客户', tone: 'neutral' }
  }

  if (linked.entity_type === 'DEAL_JOURNEY') {
    if (props.mode === 'journey') {
      return { label: '本旅程', tone: 'neutral' }
    }
    const title = linked.title?.trim() ?? ''
    const displayLabel = linked.display_label?.trim() ?? ''
    const name = title !== '' ? title : (displayLabel !== '' ? displayLabel : '业务旅程')
    return { label: name, tone: 'brand' }
  }

  const num = linked.number?.trim() ?? ''
  const cleanNum = num !== '' && !/^(djy|opp|cus|pp)_/.test(num) ? num : ''
  const suffix = cleanNum !== '' ? ` ${cleanNum}` : ''
  if (linked.entity_type === 'CONTRACT') {
    return { label: `来自合同${suffix}`, tone: 'warning' }
  }
  if (linked.entity_type === 'OPPORTUNITY') {
    return { label: `来自商机${suffix}`, tone: 'warning' }
  }
  if (linked.entity_type === 'INVOICE') {
    return { label: `来自发票${suffix}`, tone: 'warning' }
  }
  if (linked.entity_type === 'PAYMENT_PLAN') {
    return { label: '来自回款计划', tone: 'warning' }
  }
  return { label: linked.entity_type_label, tone: 'neutral' }
}

function dueBadgeTone(tone: string): 'danger' | 'warning' | null {
  if (tone === 'overdue') return 'danger'
  if (tone === 'today' || tone === 'soon') return 'warning'
  return null
}

function handleToggleCompleted(): void {
  showCompleted.value = !showCompleted.value
  if (showCompleted.value && collapsed.value) {
    collapsed.value = false
  }
}

defineExpose({
  refresh: loadTodos,
})
</script>

<template>
  <section
    v-if="items.length > 0"
    class="overflow-hidden rounded-lg border border-hairline bg-surface-inset"
    data-testid="timeline-pinned-todos"
  >
    <header class="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
      <div class="flex min-w-0 flex-wrap items-center gap-2">
        <CheckSquare class="size-icon-sm shrink-0 text-brand" aria-hidden="true" />
        <h4 class="m-0 text-body font-semibold text-foreground">{{ sectionTitle }}</h4>
        <Badge
          variant="status"
          data-tone="brand"
          class="tabular-nums font-medium"
          data-testid="timeline-pinned-todos-open-badge"
        >
          {{ openItems.length }} 项未完成<span class="hidden sm:inline"> · 置顶常驻</span>
        </Badge>
        <Badge
          v-if="overdueCount > 0"
          variant="status"
          data-tone="danger"
          class="tabular-nums font-medium"
          data-testid="timeline-pinned-todos-overdue-badge"
        >
          {{ overdueCount }} 项已逾期
        </Badge>
      </div>

      <div class="ml-auto flex items-center gap-3">
        <span
          v-if="mode === 'journey' && !isMobile"
          class="hidden text-caption text-muted-foreground lg:inline"
        >
          聚合本旅程及链上商机 / 合同 / 回款 / 发票
        </span>
        <button
          v-if="closedItems.length > 0"
          type="button"
          class="inline-flex cursor-pointer items-center gap-1 border-0 bg-transparent p-0 text-caption text-muted-foreground transition-colors hover:text-foreground"
          data-testid="timeline-pinned-todos-toggle-completed"
          @click="handleToggleCompleted"
        >
          {{ showCompleted ? '隐藏已完成' : `显示已完成 (${closedItems.length})` }}
        </button>
        <button
          type="button"
          class="inline-flex cursor-pointer items-center gap-1 border-0 bg-transparent p-0 text-caption text-muted-foreground transition-colors hover:text-foreground"
          :aria-expanded="!collapsed"
          data-testid="timeline-pinned-todos-collapse"
          @click="collapsed = !collapsed"
        >
          <span>{{ collapsed ? '展开' : '收起' }}</span>
          <ChevronDown v-if="collapsed" class="size-icon-xs" aria-hidden="true" />
          <ChevronUp v-else class="size-icon-xs" aria-hidden="true" />
        </button>
      </div>
    </header>

    <div v-if="!collapsed" class="border-t border-hairline bg-card">
      <div
        v-if="visibleItems.length === 0"
        class="px-3 py-2.5 text-caption text-muted-foreground"
        data-testid="timeline-pinned-todos-all-done"
      >
        暂无未完成协作待办
      </div>

      <ul v-else class="m-0 list-none divide-y divide-border/60 p-0">
        <li
          v-for="item in visibleItems"
          :key="item.public_id"
          class="group flex items-start gap-2 px-3 py-2 sm:items-center"
          :data-testid="`timeline-pinned-todo-row-${item.public_id}`"
        >
          <label
            :for="`timeline-pinned-todo-${item.public_id}`"
            class="-ml-2 inline-flex h-touch-target min-w-touch-target shrink-0 items-center justify-center sm:ml-0 sm:h-auto sm:min-w-0"
            :class="item.status !== 'OPEN' || item.can_operate === false || completingIds.has(item.public_id) ? 'cursor-not-allowed' : 'cursor-pointer'"
          >
            <Checkbox
              :id="`timeline-pinned-todo-${item.public_id}`"
              :checked="item.status === 'COMPLETED'"
              :disabled="item.status !== 'OPEN' || item.can_operate === false || completingIds.has(item.public_id)"
              :aria-label="item.status === 'OPEN' ? `勾选完成：${item.title}` : item.title"
              :data-testid="`timeline-pinned-todo-check-${item.public_id}`"
              @update:checked="handleCompleteTask(item)"
            />
          </label>

          <div class="min-w-0 flex-1 pt-2 sm:pt-0">
            <div class="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
              <span
                class="min-w-0 break-words text-body font-medium text-foreground"
                :class="item.status !== 'OPEN' ? 'line-through text-muted-foreground' : ''"
              >
                {{ item.title }}
              </span>

              <div class="flex min-w-0 max-w-full flex-wrap items-center gap-1.5 sm:shrink-0">
                <Badge
                  v-if="sourcePillForItem(item)"
                  variant="status"
                  :data-tone="sourcePillForItem(item)?.tone === 'neutral' ? undefined : sourcePillForItem(item)?.tone"
                  class="max-w-52 font-medium"
                  :data-testid="`timeline-pinned-todo-source-${item.public_id}`"
                >
                  <span class="truncate">{{ sourcePillForItem(item)?.label }}</span>
                </Badge>

                <span
                  v-if="item.owner_info?.name"
                  class="inline-flex items-center gap-1 text-caption text-muted-foreground"
                >
                  <span
                    v-if="!isMobile"
                    class="tone-surface inline-flex size-5 shrink-0 items-center justify-center rounded-pill text-caption font-semibold"
                    :data-tone="avatarToneForUser(Number(item.owner_id) || 0)"
                  >
                    {{ avatarInitialForName(item.owner_info.name) }}
                  </span>
                  <span>{{ item.owner_info.name }}</span>
                </span>

                <Badge
                  v-if="dueBadgeTone(formatRelativeTodoDue(item.due_at, item.status).tone)"
                  variant="status"
                  :data-tone="dueBadgeTone(formatRelativeTodoDue(item.due_at, item.status).tone) ?? undefined"
                  class="tabular-nums font-medium"
                >
                  {{ formatRelativeTodoDue(item.due_at, item.status).label }}
                </Badge>
                <span v-else class="text-caption tabular-nums text-muted-foreground">
                  {{ formatRelativeTodoDue(item.due_at, item.status).label }}
                </span>

                <span
                  v-if="item.linked_entity?.entity_status_warning"
                  class="tone-surface inline-flex items-center gap-1 rounded-sm px-1.5 py-0.5 text-caption"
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
            </div>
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
