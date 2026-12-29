<script setup lang="ts">
/**
 * 客户时间线中的正式对外跟进卡片（CRMWolf v5.1）。
 *
 * - 全面去评分：不渲染任何 0-100 分数或 60 分门槛徽标。
 * - 支持完成待办沉淀标识、单层内部评论盖楼（--surface-inset，零左侧彩边）、
 *   衍生待办内联勾选（Q3=A）、以及一键「转待办」。
 */
import { computed, ref } from 'vue'
import { getActivePinia } from 'pinia'
import {
  ArrowUpRight,
  ChevronDown,
  ChevronUp,
  ListPlus,
  Loader2,
  MessageSquare,
  RotateCw,
  Trash2,
} from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import ActivityMarkdownContent from '@/components/ActivityMarkdownContent.vue'
import DiscussionComposer from '@/components/discussions/DiscussionComposer.vue'
import {
  avatarInitialForName,
  avatarToneForUser,
  formatDiscussionTime,
  splitDiscussionContent,
  type DiscussionComposerSubmitPayload,
} from '@/components/discussions/discussionFormat'
import {
  internalDiscussionApi,
  type DiscussionItem,
} from '@/api/internalDiscussion'
import type {
  CustomerTimelineActivity,
  CustomerTimelineActivityItem,
  CustomerTimelineDerivedTodo,
} from '@/api/customerTimeline'
import {
  formatRelativeTodoDue,
  getTodoBusinessTypeLabel,
} from '@/components/todo/todoUtils'
import { useFollowUpConfirmationStore } from '@/stores/followUpConfirmation'
import { useInternalDiscussionInboxStore } from '@/stores/internalDiscussionInbox'
import {
  getActivityPrimaryContent,
  getText,
  isActivityFailed,
  isActivityProcessing,
} from '@/utils/activityPrimaryContent'
import {
  formatTimelineTime,
  getActivityStatusNotice,
  isActivityLongForm,
} from '@/utils/customerTimeline'
import { confirmDialog } from '@/utils/confirmDialog'
import { logger } from '@/utils/logger'

interface Props {
  item: CustomerTimelineActivityItem
  expanded: boolean
  highlighted?: boolean
  canDelete: boolean
  canProcess: boolean
  retrying: boolean
  readonly?: boolean
  customerName?: string
  highlightedDiscussionId?: string | null
}

const props = withDefaults(defineProps<Props>(), {
  highlighted: false,
  readonly: false,
  customerName: '',
  highlightedDiscussionId: null,
})

const emit = defineEmits<{
  toggle: []
  'open-reading': [trigger?: HTMLElement]
  process: []
  delete: []
  'view-journey': [journeyPublicId: string]
  'comment-created': []
  'comment-mutated': []
  'collaborators-granted': [userIds: number[]]
  'complete-todo': [todo: CustomerTimelineDerivedTodo]
  'convert-to-todo': [activity: CustomerTimelineActivity]
}>()

const hasPinia = getActivePinia() !== undefined
const confirmationStore = hasPinia ? useFollowUpConfirmationStore() : null
const inboxStore = hasPinia ? useInternalDiscussionInboxStore() : null

const activity = computed(() => props.item.activity)
const statusNotice = computed(() => getActivityStatusNotice(activity.value))
const creatorName = computed(() => getText(activity.value.creator_info?.name) || '系统')
const comments = computed(() => activity.value.comments ?? [])
const derivedTodos = computed(() => activity.value.derived_todos ?? [])
const mentions = computed(() => activity.value.mentions ?? [])
const sourceTask = computed(() => activity.value.source_task ?? null)
const isLongForm = computed(() => isActivityLongForm(activity.value))
const isExpanded = computed(() => props.expanded && !isLongForm.value)

const methodPillLabel = computed(() => {
  if (isActivityProcessing(activity.value)) return '整理中'
  if (isActivityFailed(activity.value)) return '整理失败'
  const method = getText(activity.value.method)
  return method !== '' ? method : '客户跟进'
})

const methodPillTone = computed<'info' | 'warning' | 'danger'>(() => {
  if (isActivityProcessing(activity.value)) return 'warning'
  if (isActivityFailed(activity.value)) return 'danger'
  return 'info'
})

const commentComposerOpen = ref(false)
const submittingComment = ref(false)
const editingCommentId = ref<string | null>(null)
const editingCommentContent = ref('')
const savingCommentEdit = ref(false)

const showInsetBlock = computed(
  () => comments.value.length > 0 || derivedTodos.value.length > 0 || commentComposerOpen.value,
)

function syncMentionBadges(): void {
  if (confirmationStore) void confirmationStore.fetchUrgentSummary().catch(() => undefined)
  if (inboxStore) void inboxStore.fetchUnreadCount().catch(() => undefined)
}

function handleHeadClick(event: MouseEvent | KeyboardEvent): void {
  if (!isLongForm.value) {
    emit('toggle')
    return
  }
  const trigger = event.currentTarget instanceof HTMLElement ? event.currentTarget : undefined
  emit('open-reading', trigger)
}

function handleOpenReadingClick(event: MouseEvent): void {
  const trigger = event.currentTarget instanceof HTMLElement ? event.currentTarget : undefined
  emit('open-reading', trigger)
}

async function handleCreateComment(payload: DiscussionComposerSubmitPayload): Promise<void> {
  if (submittingComment.value) return
  submittingComment.value = true
  try {
    const resp = await internalDiscussionApi.create({
      entity_type: 'CUSTOMER_ACTIVITY',
      entity_id: String(activity.value.id),
      content: payload.content,
      mentioned_user_ids: payload.mentionedUserIds,
      grant_collaborator_user_ids: payload.grantCollaboratorUserIds,
    })
    commentComposerOpen.value = false
    syncMentionBadges()
    if (resp.granted_collaborator_user_ids.length > 0) {
      emit('collaborators-granted', resp.granted_collaborator_user_ids)
      toast.success('内部评论已发送，并已同步添加为客户协作成员')
    } else {
      toast.success('内部评论已发送')
    }
    emit('comment-created')
  } catch (err: unknown) {
    logger.warn('[CustomerTimelineActivityCard]', '发送跟进内部评论失败', { error: err })
    toast.error('发送内部评论失败，请重试')
  } finally {
    submittingComment.value = false
  }
}

function startEditComment(comment: DiscussionItem): void {
  editingCommentId.value = comment.public_id
  editingCommentContent.value = comment.content
}

function cancelEditComment(): void {
  editingCommentId.value = null
  editingCommentContent.value = ''
}

async function saveEditComment(comment: DiscussionItem): Promise<void> {
  const trimmed = editingCommentContent.value.trim()
  if (!trimmed || savingCommentEdit.value) return
  savingCommentEdit.value = true
  try {
    await internalDiscussionApi.update(comment.public_id, {
      content: trimmed,
      mentioned_user_ids: comment.mentions
        .filter((m) => trimmed.includes(`@${m.name}`))
        .map((m) => m.user_id),
    })
    editingCommentId.value = null
    editingCommentContent.value = ''
    toast.success('评论已更新')
    emit('comment-mutated')
  } catch (err: unknown) {
    logger.warn('[CustomerTimelineActivityCard]', '更新跟进评论失败', { error: err })
    toast.error('更新评论失败，请重试')
  } finally {
    savingCommentEdit.value = false
  }
}

async function handleDeleteComment(comment: DiscussionItem): Promise<void> {
  const confirmed = await confirmDialog('确定删除这条内部评论吗？删除后无法恢复。', '删除内部评论', {
    confirmText: '删除',
    cancelText: '取消',
    variant: 'destructive',
  })
  if (!confirmed) return
  try {
    await internalDiscussionApi.remove(comment.public_id)
    toast.success('评论已删除')
    syncMentionBadges()
    emit('comment-mutated')
  } catch (err: unknown) {
    logger.warn('[CustomerTimelineActivityCard]', '删除跟进评论失败', { error: err })
    toast.error('删除评论失败，请重试')
  }
}

function handleDerivedTodoCheck(todo: CustomerTimelineDerivedTodo): void {
  if (props.readonly || todo.status !== 'OPEN' || !todo.can_operate) return
  emit('complete-todo', todo)
}

function derivedTodoBusinessLabel(todo: CustomerTimelineDerivedTodo): string {
  const raw = todo.business_type_label.trim()
  return raw !== '' ? raw : getTodoBusinessTypeLabel(todo.business_type)
}
</script>

<template>
  <article
    class="flex flex-col gap-2.5 rounded-xl border border-hairline bg-card p-3.5 transition-colors max-md:rounded-[var(--mobile-card-radius)] max-md:border-0 max-md:shadow-1"
    :class="{
      'bg-muted/35': isActivityProcessing(activity),
      'is-highlighted bg-brand/[0.04] ring-2 ring-brand/30': highlighted,
    }"
    data-testid="timeline-activity"
    :data-expanded="isExpanded"
    :data-activity-id="item.id"
  >
    <!-- 顶部抬头：跟进方式 + 待办沉淀标签 + 时间与操作 -->
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex min-w-0 flex-wrap items-center gap-1.5">
        <span
          class="tone-surface inline-flex items-center rounded-md px-2 py-0.5 text-caption font-medium"
          :data-tone="methodPillTone"
          data-testid="timeline-activity-method-pill"
        >
          {{ methodPillLabel }}
        </span>

        <span
          v-if="sourceTask !== null"
          class="inline-flex items-center rounded-md bg-muted px-2 py-0.5 text-caption font-medium text-muted-foreground"
          data-testid="timeline-activity-source-type-pill"
        >
          {{ sourceTask.business_type_label }}
        </span>

        <span
          v-if="sourceTask !== null"
          class="tone-surface inline-flex items-center rounded-md px-2 py-0.5 text-caption font-medium"
          data-tone="success"
          data-testid="timeline-activity-completed-badge"
        >
          完成待办沉淀
        </span>
      </div>

      <div class="ml-auto flex shrink-0 items-center gap-2">
        <time class="whitespace-nowrap text-caption tabular-nums text-muted-foreground" :datetime="item.occurred_at">
          {{ formatTimelineTime(item.occurred_at) }}
        </time>

        <button
          v-if="isLongForm"
          type="button"
          class="inline-flex cursor-pointer items-center gap-0.5 rounded-md border-0 bg-transparent px-1.5 py-0.5 text-caption font-medium text-brand transition-colors hover:bg-brand/10"
          data-testid="timeline-activity-open-reading"
          @click.stop="handleOpenReadingClick"
        >
          <span>阅读全文</span>
          <ArrowUpRight class="size-icon-xs" aria-hidden="true" />
        </button>

        <button
          v-else
          type="button"
          class="inline-flex size-6 cursor-pointer items-center justify-center rounded-md border-0 bg-transparent text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
          :aria-expanded="isExpanded"
          :aria-label="isExpanded ? '收起' : '展开'"
          data-testid="timeline-activity-toggle"
          @click.stop="emit('toggle')"
        >
          <ChevronUp v-if="isExpanded" class="size-icon-xs" aria-hidden="true" />
          <ChevronDown v-else class="size-icon-xs" aria-hidden="true" />
        </button>

        <button
          v-if="canDelete && !readonly"
          type="button"
          class="inline-flex size-6 cursor-pointer items-center justify-center rounded-md border-0 bg-transparent text-muted-foreground transition-colors hover:bg-muted hover:text-tone-danger"
          aria-label="删除跟进"
          data-testid="timeline-activity-delete"
          @click.stop="emit('delete')"
        >
          <Trash2 class="size-icon-xs" aria-hidden="true" />
        </button>
      </div>
    </div>

    <!-- 摘要标题与元信息行 -->
    <div
      class="flex cursor-pointer flex-col gap-1"
      tabindex="-1"
      @click="handleHeadClick($event)"
      @keydown.enter.prevent="handleHeadClick($event)"
    >
      <div
        class="line-clamp-2 break-words text-body font-semibold leading-snug text-foreground"
        data-testid="timeline-activity-summary"
      >
        {{ activity.display_summary }}
      </div>

      <div class="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-caption text-muted-foreground">
        <div class="flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-0.5">
          <span>{{ creatorName }}</span>

          <template v-if="item.journey !== null">
            <span aria-hidden="true">·</span>
            <button
              type="button"
              class="max-w-56 cursor-pointer truncate border-0 bg-transparent p-0 text-caption font-medium text-brand hover:underline disabled:cursor-default disabled:text-muted-foreground disabled:no-underline"
              :disabled="item.journey.status === 'ARCHIVED'"
              @click.stop="emit('view-journey', item.journey.public_id)"
            >
              {{ item.journey.name }}
            </button>
          </template>

          <template v-if="sourceTask !== null">
            <span aria-hidden="true">·</span>
            <span class="truncate">源自待办「{{ sourceTask.title }}」</span>
          </template>

          <template v-if="mentions.length > 0">
            <span aria-hidden="true">·</span>
            <span class="inline-flex flex-wrap items-center gap-1">
              <span
                v-for="mention in mentions"
                :key="mention.user_id"
                class="rounded bg-brand/10 px-1 py-0.5 text-caption font-medium text-brand"
              >
                @{{ mention.name }}
              </span>
            </span>
          </template>
        </div>

        <div class="ml-auto flex shrink-0 items-center gap-1.5">
          <span
            v-if="statusNotice !== null"
            class="inline-flex items-center gap-1 text-caption"
            :class="statusNotice.state === 'failed' ? 'text-tone-danger' : 'text-muted-foreground'"
            :data-activity-processing-status="statusNotice.state"
          >
            <Loader2 v-if="statusNotice.state === 'pending'" class="size-icon-xs animate-spin" aria-hidden="true" />
            <span>{{ statusNotice.text }}</span>
          </span>
          <button
            v-if="canProcess && !readonly"
            type="button"
            class="inline-flex cursor-pointer items-center gap-1 rounded border-0 bg-transparent px-1 py-0.5 text-caption font-medium text-brand hover:bg-brand/10 disabled:opacity-50"
            :disabled="retrying"
            data-activity-retry-btn
            @click.stop="emit('process')"
          >
            <RotateCw class="size-3" :class="{ 'animate-spin': retrying }" aria-hidden="true" />
            <span>{{ retrying ? '整理中…' : '重试' }}</span>
          </button>
          <span
            v-else-if="statusNotice === null && activity.processing_status === 'COMPLETED'"
            class="text-caption text-muted-foreground/80"
          >
            AI 已整理摘要
          </span>
        </div>
      </div>
    </div>

    <!-- 展开后的正文内容 -->
    <div
      v-if="isExpanded"
      class="rounded-xl border border-hairline bg-muted/30 p-3 text-body text-foreground"
      data-testid="timeline-activity-body"
    >
      <ActivityMarkdownContent :content="getActivityPrimaryContent(activity, { markdown: true })" />
    </div>

    <!-- 单层内部评论 + 衍生待办（统一 --surface-inset 柔和背景，零左侧彩边） -->
    <div
      v-if="showInsetBlock"
      class="flex flex-col gap-2 rounded-xl bg-muted/60 p-3"
      data-testid="timeline-activity-inset"
    >
      <!-- 单层内部评论列表 -->
      <div v-if="comments.length > 0" class="flex flex-col gap-2" data-testid="timeline-activity-comments">
        <div
          v-for="(comment, idx) in comments"
          :key="comment.public_id"
          :data-discussion-id="comment.public_id"
          class="flex flex-col gap-1 rounded-md px-1 py-0.5 transition-colors"
          :class="[
            idx > 0 ? 'border-t border-border/60 pt-2' : '',
            highlightedDiscussionId === comment.public_id ? 'bg-brand/10' : '',
          ]"
        >
          <div class="flex flex-wrap items-start justify-between gap-2">
            <div class="min-w-0 flex-1 text-body leading-snug text-foreground">
              <span class="mr-1.5 inline-flex items-center rounded border border-hairline bg-card px-1.5 py-0.5 align-middle text-caption font-medium text-muted-foreground">
                仅内部
              </span>
              <strong class="font-semibold text-foreground">{{ comment.author.name }}</strong>
              <span v-if="comment.author.role_label" class="text-caption text-muted-foreground">（{{ comment.author.role_label }}）</span>
              <span class="text-muted-foreground">：</span>

              <template v-if="editingCommentId !== comment.public_id">
                <span v-if="comment.is_deleted" class="text-caption italic text-muted-foreground">
                  该评论已被作者删除
                </span>
                <span v-else class="whitespace-pre-wrap break-words">
                  <template
                    v-for="(seg, sIdx) in splitDiscussionContent(comment.content, comment.mentions)"
                    :key="sIdx"
                  >
                    <span
                      v-if="seg.isMention"
                      class="inline rounded bg-brand/10 px-1 py-0.5 font-medium text-brand"
                    >
                      {{ seg.text }}
                    </span>
                    <template v-else>{{ seg.text }}</template>
                  </template>
                </span>
              </template>
            </div>

            <div class="flex shrink-0 items-center gap-2 text-caption text-muted-foreground">
              <span class="whitespace-nowrap tabular-nums">
                {{ formatDiscussionTime(comment.created_time) }}<template v-if="comment.is_edited"> · 已编辑</template>
              </span>
              <template v-if="!readonly && !comment.is_deleted && editingCommentId !== comment.public_id">
                <button
                  v-if="comment.can_edit"
                  type="button"
                  class="cursor-pointer border-0 bg-transparent p-0 text-caption text-muted-foreground hover:text-foreground"
                  @click.stop="startEditComment(comment)"
                >
                  编辑
                </button>
                <button
                  v-if="comment.can_delete"
                  type="button"
                  class="cursor-pointer border-0 bg-transparent p-0 text-caption text-muted-foreground hover:text-tone-danger"
                  @click.stop="handleDeleteComment(comment)"
                >
                  删除
                </button>
              </template>
            </div>
          </div>

          <div v-if="editingCommentId === comment.public_id" class="mt-1 flex flex-col gap-1.5">
            <textarea
              v-model="editingCommentContent"
              rows="2"
              class="w-full resize-y rounded-lg border border-border bg-card px-2.5 py-2 text-body text-foreground outline-none focus:border-brand max-md:text-body-strong"
              :disabled="savingCommentEdit"
            />
            <div class="flex justify-end gap-1.5">
              <Button type="button" variant="ghost" size="sm" :disabled="savingCommentEdit" @click="cancelEditComment">
                取消
              </Button>
              <Button
                type="button"
                size="sm"
                :disabled="savingCommentEdit || !editingCommentContent.trim()"
                @click="saveEditComment(comment)"
              >
                保存
              </Button>
            </div>
          </div>
        </div>
      </div>

      <!-- 衍生待办挂载行 -->
      <div
        v-if="derivedTodos.length > 0"
        class="flex flex-col gap-1.5"
        :class="comments.length > 0 ? 'border-t border-border/60 pt-2' : ''"
        data-testid="timeline-activity-derived-todos"
      >
        <div
          v-for="todo in derivedTodos"
          :key="todo.public_id"
          class="flex flex-wrap items-center justify-between gap-2 text-caption"
          :data-testid="`timeline-activity-derived-todo-${todo.public_id}`"
        >
          <div class="flex min-w-0 flex-1 items-center gap-2">
            <Checkbox
              :checked="todo.status === 'COMPLETED'"
              :disabled="readonly || todo.status !== 'OPEN' || !todo.can_operate"
              :aria-label="todo.status === 'OPEN' ? `完成待办：${todo.title}` : todo.title"
              @update:checked="handleDerivedTodoCheck(todo)"
            />
            <span
              class="min-w-0 truncate text-body font-medium"
              :class="todo.status !== 'OPEN' ? 'line-through text-muted-foreground' : 'text-foreground'"
            >
              {{ todo.title }}
            </span>
            <span class="inline-flex shrink-0 items-center rounded-md border border-hairline bg-card px-1.5 py-0.5 text-caption font-medium text-muted-foreground">
              {{ derivedTodoBusinessLabel(todo) }}
            </span>
          </div>

          <div class="flex shrink-0 items-center gap-2 text-caption text-muted-foreground">
            <span v-if="todo.owner_name" class="inline-flex items-center gap-1">
              <span
                class="tone-surface inline-flex size-4 shrink-0 items-center justify-center rounded-full text-caption font-semibold"
                :data-tone="avatarToneForUser(Number(todo.owner_id) || 0)"
              >
                {{ avatarInitialForName(todo.owner_name) }}
              </span>
              <span>{{ todo.owner_name }}</span>
            </span>
            <span v-if="todo.due_at" class="tabular-nums">
              {{ formatRelativeTodoDue(todo.due_at, todo.status).label }}
            </span>
          </div>
        </div>
      </div>

      <!-- 内联内部评论输入框 -->
      <div
        v-if="commentComposerOpen && !readonly"
        :class="comments.length > 0 || derivedTodos.length > 0 ? 'border-t border-border/60 pt-2' : ''"
        data-testid="timeline-activity-comment-composer"
      >
        <DiscussionComposer
          entity-type="CUSTOMER_ACTIVITY"
          :entity-id="String(activity.id)"
          :customer-name="props.customerName"
          placeholder="针对这条跟进发内部评论，敲 @ 提醒同事..."
          submit-label="发送评论"
          compact
          autofocus
          :submitting="submittingComment"
          @submit="handleCreateComment"
          @cancel="commentComposerOpen = false"
        />
      </div>
    </div>

    <!-- 底部轻操作栏 -->
    <div
      v-if="!readonly"
      class="flex flex-wrap items-center justify-between gap-2 pt-0.5"
    >
      <div class="flex items-center gap-3">
        <button
          type="button"
          class="inline-flex cursor-pointer items-center gap-1 rounded-md border-0 bg-transparent px-1 py-0.5 text-caption text-muted-foreground transition-colors hover:bg-wash-hover hover:text-foreground"
          :data-testid="`timeline-activity-comment-btn-${activity.id}`"
          @click.stop="commentComposerOpen = !commentComposerOpen"
        >
          <MessageSquare class="size-icon-xs" aria-hidden="true" />
          <span>{{ comments.length > 0 ? `内部评论 (${comments.length})` : '内部评论' }}</span>
        </button>

        <button
          type="button"
          class="inline-flex cursor-pointer items-center gap-1 rounded-md border-0 bg-transparent px-1 py-0.5 text-caption font-medium text-muted-foreground transition-colors hover:bg-wash-hover hover:text-brand"
          :data-testid="`timeline-activity-convert-todo-btn-${activity.id}`"
          @click.stop="emit('convert-to-todo', activity)"
        >
          <ListPlus class="size-icon-xs" aria-hidden="true" />
          <span>转待办</span>
        </button>
      </div>
    </div>
  </article>
</template>
