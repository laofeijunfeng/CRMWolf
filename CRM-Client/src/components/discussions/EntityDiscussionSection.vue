<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { Loader2, MessageSquare, Pencil, Reply, Trash2 } from 'lucide-vue-next'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { DetailGroup } from '@/components/ui/detail-sheet'
import {
  internalDiscussionApi,
  type DiscussionEntityType,
  type DiscussionItem,
  type DiscussionListResponse,
  type DiscussionScopeFilter,
} from '@/api/internalDiscussion'
import { confirmDialog } from '@/utils/confirmDialog'
import { logger } from '@/utils/logger'
import { toast } from 'vue-sonner'
import DiscussionComposer from './DiscussionComposer.vue'
import {
  avatarInitialForName,
  avatarToneForUser,
  formatDiscussionTime,
  splitDiscussionContent,
  type DiscussionComposerExpose,
  type DiscussionComposerSubmitPayload,
} from './discussionFormat'

interface Props {
  entityType: DiscussionEntityType
  entityId: string
  targetDiscussionId?: string | null | undefined
  embedded?: boolean | undefined
  readonly?: boolean | undefined
}
const props = withDefaults(defineProps<Props>(), {
  targetDiscussionId: null,
  embedded: true,
  readonly: false,
})

const emit = defineEmits<{
  'count-change': [count: number]
  'collaborators-granted': [userIds: number[]]
}>()

const loading = ref(false)
const loadError = ref<string | null>(null)
const data = ref<DiscussionListResponse | null>(null)
const activeScope = ref<DiscussionScopeFilter>('all')

const rootComposerRef = ref<DiscussionComposerExpose | null>(null)
const sectionContentRef = ref<HTMLElement | null>(null)
const submittingRoot = ref(false)

const replyingToPublicId = ref<string | null>(null)
const submittingReply = ref(false)

const editingPublicId = ref<string | null>(null)
const editingContent = ref('')
const savingEdit = ref(false)

const highlightedPublicId = ref<string | null>(null)
let highlightTimer: number | undefined

const sectionTitle = computed(() => {
  if (props.entityType === 'CUSTOMER') return '客户内部讨论'
  if (props.entityType === 'CONTRACT') return '合同内部讨论'
  return '内部讨论'
})

const composerPlaceholder = computed(() => {
  if (props.entityType === 'CUSTOMER') return '在客户下发起内部讨论，输入 @ 提醒同事...'
  if (props.entityType === 'OPPORTUNITY') return '在商机下发起内部讨论，输入 @ 提醒同事...'
  if (props.entityType === 'CONTRACT') return '在合同下发起讨论，输入 @ 提醒同事...'
  return '在业务旅程下发起内部讨论，输入 @ 提醒同事...'
})

const submitButtonLabel = computed(() => {
  if (props.entityType === 'DEAL_JOURNEY') return '发送讨论'
  return '发送'
})

const scopeTabs = computed<{ key: DiscussionScopeFilter; label: string; count: number }[]>(() => {
  if (props.entityType !== 'DEAL_JOURNEY' || !data.value) return []
  const labels: Record<DiscussionScopeFilter, string> = {
    all: '全部',
    journey: '本旅程',
    opportunity: '商机',
    contract: '合同',
  }
  const counts = data.value.counts
  return data.value.available_scopes.map(key => ({
    key,
    label: labels[key],
    count: counts[key],
  }))
})

const totalCount = computed(() => data.value?.total_count ?? 0)
const items = computed<DiscussionItem[]>(() => data.value?.items ?? [])

async function fetchDiscussions(scope: DiscussionScopeFilter = activeScope.value): Promise<void> {
  if (!props.entityId) return
  loading.value = true
  loadError.value = null
  try {
    const resp = await internalDiscussionApi.list({
      entityType: props.entityType,
      entityId: props.entityId,
      scope,
    })
    data.value = resp
    activeScope.value = resp.scope
    emit('count-change', resp.total_count)
    if (props.targetDiscussionId !== null && props.targetDiscussionId !== undefined && props.targetDiscussionId !== '') {
      await focusTargetDiscussion(props.targetDiscussionId)
    }
  } catch (err: unknown) {
    logger.warn('[EntityDiscussionSection]', '加载内部讨论失败', { error: err })
    loadError.value = '加载内部讨论失败'
  } finally {
    loading.value = false
  }
}

async function focusTargetDiscussion(publicId: string): Promise<void> {
  if (!publicId) return
  await nextTick()
  const selector = `[data-discussion-id="${CSS.escape(publicId)}"]`
  const el =
    sectionContentRef.value?.querySelector<HTMLElement>(selector)
    ?? document.querySelector<HTMLElement>(selector)
  if (!el) return
  highlightedPublicId.value = publicId
  el.scrollIntoView({ behavior: 'smooth', block: 'center' })
  if (highlightTimer !== undefined) {
    window.clearTimeout(highlightTimer)
  }
  highlightTimer = window.setTimeout(() => {
    highlightedPublicId.value = null
  }, 4000)
}

watch(
  () => [props.entityType, props.entityId],
  () => {
    activeScope.value = 'all'
    replyingToPublicId.value = null
    editingPublicId.value = null
    void fetchDiscussions('all')
  },
  { immediate: true },
)

watch(
  () => props.targetDiscussionId,
  nextId => {
    if (nextId !== null && nextId !== undefined && nextId !== '' && data.value) {
      const inCurrent = items.value.some(
        root =>
          root.public_id === nextId || root.replies.some(reply => reply.public_id === nextId),
      )
      if (!inCurrent && activeScope.value !== 'all') {
        void fetchDiscussions('all')
      } else {
        void focusTargetDiscussion(nextId)
      }
    }
  },
)

function handleScopeChange(scope: DiscussionScopeFilter): void {
  if (scope === activeScope.value) return
  activeScope.value = scope
  void fetchDiscussions(scope)
}

async function handleCreateRoot(payload: DiscussionComposerSubmitPayload): Promise<void> {
  submittingRoot.value = true
  try {
    const resp = await internalDiscussionApi.create({
      entity_type: payload.entityType,
      entity_id: payload.entityId,
      content: payload.content,
      mentioned_user_ids: payload.mentionedUserIds,
      grant_collaborator_user_ids: payload.grantCollaboratorUserIds,
    })
    rootComposerRef.value?.reset()
    if (resp.granted_collaborator_user_ids.length > 0) {
      emit('collaborators-granted', resp.granted_collaborator_user_ids)
      toast.success('讨论已发送，并已同步添加为客户协作成员（仅查看）')
    } else {
      toast.success('讨论已发送')
    }
    const scopeMatchesTarget =
      activeScope.value === 'all'
      || (activeScope.value === 'journey' && payload.entityType === 'DEAL_JOURNEY')
      || (activeScope.value === 'opportunity' && payload.entityType === 'OPPORTUNITY')
      || (activeScope.value === 'contract' && payload.entityType === 'CONTRACT')
    const nextScope: DiscussionScopeFilter = scopeMatchesTarget ? activeScope.value : 'all'
    activeScope.value = nextScope
    await fetchDiscussions(nextScope)
  } catch (err: unknown) {
    logger.warn('[EntityDiscussionSection]', '发送讨论失败', { error: err })
    toast.error('发送失败，请重试')
  } finally {
    submittingRoot.value = false
  }
}

async function handleCreateReply(
  root: DiscussionItem,
  payload: DiscussionComposerSubmitPayload,
): Promise<void> {
  submittingReply.value = true
  try {
    const resp = await internalDiscussionApi.create({
      entity_type: root.entity_type,
      entity_id: root.entity_id,
      parent_public_id: root.public_id,
      content: payload.content,
      mentioned_user_ids: payload.mentionedUserIds,
      grant_collaborator_user_ids: payload.grantCollaboratorUserIds,
    })
    replyingToPublicId.value = null
    if (resp.granted_collaborator_user_ids.length > 0) {
      emit('collaborators-granted', resp.granted_collaborator_user_ids)
      toast.success('回复已发送，并已同步添加为客户协作成员（仅查看）')
    } else {
      toast.success('回复已发送')
    }
    await fetchDiscussions(activeScope.value)
  } catch (err: unknown) {
    logger.warn('[EntityDiscussionSection]', '回复讨论失败', { error: err })
    toast.error('回复失败，请重试')
  } finally {
    submittingReply.value = false
  }
}

function startEdit(item: DiscussionItem): void {
  editingPublicId.value = item.public_id
  editingContent.value = item.content
}

function cancelEdit(): void {
  editingPublicId.value = null
  editingContent.value = ''
}

async function saveEdit(item: DiscussionItem): Promise<void> {
  const trimmed = editingContent.value.trim()
  if (!trimmed || savingEdit.value) return
  savingEdit.value = true
  try {
    await internalDiscussionApi.update(item.public_id, {
      content: trimmed,
      mentioned_user_ids: item.mentions
        .filter(m => trimmed.includes(`@${m.name}`))
        .map(m => m.user_id),
    })
    editingPublicId.value = null
    editingContent.value = ''
    toast.success('讨论已更新')
    await fetchDiscussions(activeScope.value)
  } catch (err: unknown) {
    logger.warn('[EntityDiscussionSection]', '更新讨论失败', { error: err })
    toast.error('更新失败，请重试')
  } finally {
    savingEdit.value = false
  }
}

async function handleDelete(item: DiscussionItem): Promise<void> {
  const hasReplies = item.parent_public_id === null && item.replies.length > 0
  const message = hasReplies
    ? '该讨论下已有同事回复。删除后你的发言将显示为「该讨论已被作者删除」，同事回复会被保留。'
    : '确定删除这条内部讨论吗？删除后无法恢复。'
  const confirmed = await confirmDialog(message, '删除内部讨论', {
    confirmText: '删除',
    cancelText: '取消',
    variant: 'destructive',
  })
  if (!confirmed) return

  try {
    await internalDiscussionApi.remove(item.public_id)
    toast.success('讨论已删除')
    await fetchDiscussions(activeScope.value)
  } catch (err: unknown) {
    logger.warn('[EntityDiscussionSection]', '删除讨论失败', { error: err })
    toast.error('删除失败，请重试')
  }
}

defineExpose({ refresh: () => fetchDiscussions(activeScope.value) })
</script>

<template>
  <DetailGroup
    :title="sectionTitle"
    :count="totalCount"
    :icon="MessageSquare"
    tone="brand"
    :show-head="embedded"
    data-testid="entity-discussion-section"
  >
    <template #headerExtra>
      <span v-if="entityType === 'CUSTOMER'" class="text-caption text-muted-foreground">
        与「客户动态」彻底分轨
      </span>

      <Badge
        v-else-if="entityType === 'CONTRACT'"
        variant="status"
        data-tone="warning"
        class="font-medium"
      >
        无查看权者自动脱敏
      </Badge>

      <div
        v-else-if="entityType === 'DEAL_JOURNEY' && scopeTabs.length > 0"
        class="inline-flex flex-wrap items-center gap-1 rounded-pill bg-[var(--surface-segmented)] p-0.5"
        role="tablist"
        aria-label="筛选内部讨论来源"
        data-testid="journey-discussion-scope-tabs"
      >
        <button
          v-for="tab in scopeTabs"
          :key="tab.key"
          type="button"
          role="tab"
          :aria-selected="activeScope === tab.key"
          class="inline-flex items-center gap-1 rounded-pill border-0 px-2.5 py-0.5 text-caption font-medium transition-colors"
          :class="
            activeScope === tab.key
              ? 'bg-card text-foreground shadow-1'
              : 'bg-transparent text-muted-foreground hover:text-foreground'
          "
          :data-testid="`journey-discussion-scope-${tab.key}`"
          @click="handleScopeChange(tab.key)"
        >
          <span>{{ tab.label }}</span>
          <span class="opacity-75 tabular-nums">{{ tab.count }}</span>
        </button>
      </div>
    </template>

    <!-- Customer tab 4 standalone header -->
    <div
      v-if="!embedded"
      class="flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-2"
    >
      <div class="inline-flex items-center gap-1.5 text-body font-semibold text-foreground">
        <MessageSquare class="size-icon-sm text-brand" aria-hidden="true" />
        <span>{{ sectionTitle }}</span>
        <span class="text-caption text-muted-foreground tabular-nums">{{ totalCount }}</span>
      </div>
      <span class="text-caption text-muted-foreground">与「客户动态」彻底分轨</span>
    </div>

    <div ref="sectionContentRef" class="flex min-w-0 flex-col gap-3">
      <div
        v-if="loading && !data"
        class="flex items-center justify-center gap-2 rounded-lg bg-surface-inset px-3 py-5 text-caption text-muted-foreground"
      >
        <Loader2 class="size-icon-sm animate-spin text-muted-foreground" aria-hidden="true" />
        <span>正在加载内部讨论…</span>
      </div>

      <div
        v-else-if="loadError"
        class="flex items-center justify-center gap-2 rounded-lg bg-surface-inset px-3 py-5 text-caption text-muted-foreground"
      >
        <span class="text-tone-danger">{{ loadError }}</span>
        <Button type="button" variant="outline" size="sm" @click="fetchDiscussions()">
          重试
        </Button>
      </div>

      <div
        v-else-if="items.length === 0"
        class="flex items-center justify-center rounded-lg bg-surface-inset px-3 py-5 text-caption text-muted-foreground"
        data-testid="discussion-empty-state"
      >
        还没有内部讨论
      </div>

      <div v-else class="flex flex-col gap-2.5" data-testid="discussion-list">
        <article
          v-for="root in items"
          :key="root.public_id"
          :data-discussion-id="root.public_id"
          class="flex flex-col gap-1.5 rounded-lg border px-3 py-2.5 transition-colors"
          :class="
            highlightedPublicId === root.public_id
              ? 'border-brand bg-brand/5'
              : 'border-hairline bg-card'
          "
        >
          <div class="flex min-w-0 items-start gap-2">
            <span
              class="tone-surface inline-flex size-control-sm shrink-0 items-center justify-center rounded-pill text-caption font-semibold"
              :data-tone="avatarToneForUser(root.author.id)"
            >
              {{ avatarInitialForName(root.author.name) }}
            </span>

            <div class="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-x-2 gap-y-1">
              <div class="flex min-w-0 flex-wrap items-center gap-1.5">
                <span class="text-body font-semibold text-foreground">{{ root.author.name }}</span>
                <span
                  v-if="root.author.role_label"
                  class="rounded-sm bg-surface-inset px-1.5 py-0.5 text-caption text-muted-foreground"
                >
                  {{ root.author.role_label }}
                </span>
                <Badge
                  v-if="entityType === 'DEAL_JOURNEY' && root.source_badge"
                  variant="status"
                  :data-tone="root.source_badge.entity_type === 'CONTRACT' ? 'warning' : 'brand'"
                  class="font-medium"
                >
                  {{ root.source_badge.short_label }}
                </Badge>
              </div>
              <span class="whitespace-nowrap text-caption text-muted-foreground">
                {{ formatDiscussionTime(root.created_time) }}
                <template v-if="root.is_edited"> · 已编辑</template>
              </span>
            </div>
          </div>

          <div v-if="editingPublicId === root.public_id" class="flex flex-col gap-1.5 sm:pl-9">
            <textarea
              v-model="editingContent"
              rows="2"
              class="w-full resize-y rounded-md border border-border bg-card px-2.5 py-2 text-body text-foreground outline-none focus:border-brand"
              :disabled="savingEdit"
              data-testid="discussion-edit-textarea"
            />
            <div class="flex justify-end gap-1.5">
              <Button type="button" variant="ghost" size="sm" :disabled="savingEdit" @click="cancelEdit">
                取消
              </Button>
              <Button
                type="button"
                size="sm"
                :disabled="savingEdit || !editingContent.trim()"
                data-testid="discussion-edit-save-btn"
                @click="saveEdit(root)"
              >
                保存
              </Button>
            </div>
          </div>

          <p v-else-if="root.is_deleted" class="m-0 text-caption italic text-muted-foreground sm:pl-9">
            该讨论已被作者删除
          </p>

          <p v-else class="m-0 whitespace-pre-wrap break-words text-body text-foreground sm:pl-9">
            <template
              v-for="(seg, idx) in splitDiscussionContent(root.content, root.mentions)"
              :key="idx"
            >
              <span
                v-if="seg.isMention"
                class="tone-surface inline rounded-sm px-1 py-0.5 font-medium"
                data-tone="brand"
              >
                {{ seg.text }}
              </span>
              <template v-else>{{ seg.text }}</template>
            </template>
          </p>

          <div
            v-if="!readonly && !root.is_deleted && editingPublicId !== root.public_id"
            class="flex items-center gap-2.5 sm:pl-9"
          >
            <button
              type="button"
              class="inline-flex items-center gap-1 rounded-sm border-0 bg-transparent px-1 py-0.5 text-caption text-muted-foreground transition-colors hover:bg-wash-hover hover:text-foreground"
              :data-testid="`discussion-reply-btn-${root.public_id}`"
              @click="replyingToPublicId = replyingToPublicId === root.public_id ? null : root.public_id"
            >
              <Reply class="size-icon-xs" aria-hidden="true" />
              <span>回复</span>
            </button>
            <button
              v-if="root.can_edit"
              type="button"
              class="inline-flex items-center gap-1 rounded-sm border-0 bg-transparent px-1 py-0.5 text-caption text-muted-foreground transition-colors hover:bg-wash-hover hover:text-foreground"
              :data-testid="`discussion-edit-btn-${root.public_id}`"
              @click="startEdit(root)"
            >
              <Pencil class="size-icon-xs" aria-hidden="true" />
              <span>编辑</span>
            </button>
            <button
              v-if="root.can_delete"
              type="button"
              class="inline-flex items-center gap-1 rounded-sm border-0 bg-transparent px-1 py-0.5 text-caption text-muted-foreground transition-colors hover:bg-wash-hover hover:text-tone-danger"
              :data-testid="`discussion-delete-btn-${root.public_id}`"
              @click="handleDelete(root)"
            >
              <Trash2 class="size-icon-xs" aria-hidden="true" />
              <span>删除</span>
            </button>
          </div>

          <div
            v-if="root.replies.length > 0"
            class="flex flex-col gap-1.5 rounded-md bg-surface-inset px-2.5 py-2 sm:ml-9"
          >
            <div
              v-for="(reply, rIdx) in root.replies"
              :key="reply.public_id"
              :data-discussion-id="reply.public_id"
              class="flex flex-col gap-1 rounded-sm px-1.5 py-1"
              :class="[
                rIdx > 0 ? 'border-t border-hairline pt-2' : '',
                highlightedPublicId === reply.public_id ? 'bg-brand/10' : '',
              ]"
            >
              <div class="flex items-center justify-between gap-2">
                <span class="text-caption font-semibold text-foreground">
                  {{ reply.author.name }}<template v-if="reply.author.role_label">（{{ reply.author.role_label }}）</template>
                </span>
                <span class="whitespace-nowrap text-caption text-muted-foreground">
                  {{ formatDiscussionTime(reply.created_time) }}
                  <template v-if="reply.is_edited"> · 已编辑</template>
                </span>
              </div>

              <div v-if="editingPublicId === reply.public_id" class="flex flex-col gap-1.5">
                <textarea
                  v-model="editingContent"
                  rows="2"
                  class="w-full resize-y rounded-md border border-border bg-card px-2.5 py-2 text-body text-foreground outline-none focus:border-brand"
                  :disabled="savingEdit"
                />
                <div class="flex justify-end gap-1.5">
                  <Button type="button" variant="ghost" size="sm" :disabled="savingEdit" @click="cancelEdit">
                    取消
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    :disabled="savingEdit || !editingContent.trim()"
                    @click="saveEdit(reply)"
                  >
                    保存
                  </Button>
                </div>
              </div>

              <p v-else class="m-0 whitespace-pre-wrap break-words text-body text-foreground">
                <template
                  v-for="(seg, idx) in splitDiscussionContent(reply.content, reply.mentions)"
                  :key="idx"
                >
                  <span
                    v-if="seg.isMention"
                    class="tone-surface inline rounded-sm px-1 py-0.5 font-medium"
                    data-tone="brand"
                  >
                    {{ seg.text }}
                  </span>
                  <template v-else>{{ seg.text }}</template>
                </template>
              </p>

              <div
                v-if="!readonly && (reply.can_edit || reply.can_delete) && editingPublicId !== reply.public_id"
                class="flex items-center gap-2"
              >
                <button
                  v-if="reply.can_edit"
                  type="button"
                  class="rounded-sm border-0 bg-transparent px-1 py-0.5 text-caption text-muted-foreground transition-colors hover:bg-wash-hover hover:text-foreground"
                  @click="startEdit(reply)"
                >
                  编辑
                </button>
                <button
                  v-if="reply.can_delete"
                  type="button"
                  class="rounded-sm border-0 bg-transparent px-1 py-0.5 text-caption text-muted-foreground transition-colors hover:bg-wash-hover hover:text-tone-danger"
                  @click="handleDelete(reply)"
                >
                  删除
                </button>
              </div>
            </div>
          </div>

          <div v-if="replyingToPublicId === root.public_id && !readonly" class="mt-1 sm:ml-9">
            <DiscussionComposer
              :entity-type="root.entity_type"
              :entity-id="root.entity_id"
              :customer-name="data?.customer_name ?? ''"
              :placeholder="`回复 ${root.author.name}，敲 @ 可提醒其他同事...`"
              submit-label="回复"
              compact
              autofocus
              :submitting="submittingReply"
              @submit="handleCreateReply(root, $event)"
              @cancel="replyingToPublicId = null"
            />
          </div>
        </article>
      </div>

      <div
        v-if="entityType === 'CONTRACT'"
        class="rounded-md bg-surface-inset px-3 py-2 text-caption text-muted-foreground"
      >
        客户协作成员可只读查看合同并参与讨论；讨论绝不绕过审批改动合同状态或金额。
      </div>

      <div v-if="!readonly" class="pb-[var(--safe-bottom)]">
        <DiscussionComposer
          ref="rootComposerRef"
          :entity-type="entityType"
          :entity-id="entityId"
          :customer-name="data?.customer_name ?? ''"
          :placeholder="composerPlaceholder"
          :submit-label="submitButtonLabel"
          :attachable-targets="data?.attachable_targets ?? []"
          :submitting="submittingRoot"
          @submit="handleCreateRoot"
        />
      </div>
    </div>
  </DetailGroup>
</template>
