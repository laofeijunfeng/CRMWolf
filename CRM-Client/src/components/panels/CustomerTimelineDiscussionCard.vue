<script setup lang="ts">
/**
 * 统一时间线中的内部讨论卡片。
 *
 * 视觉与正式客户跟进清晰区隔：淡品牌底色 + 左侧品牌细边 + 「仅内部」标签 + 历史来源胶囊。
 * 支持 @同事 高亮、单层回复、原地编辑/删除以及深链 4 秒高亮定位。
 */
import { computed, ref } from 'vue'
import { Pencil, Reply, Trash2 } from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  internalDiscussionApi,
  type DiscussionItem,
} from '@/api/internalDiscussion'
import type { CustomerTimelineDiscussionItem } from '@/api/customerTimeline'
import DiscussionComposer from '@/components/discussions/DiscussionComposer.vue'
import {
  formatDiscussionTime,
  splitDiscussionContent,
  type DiscussionComposerSubmitPayload,
} from '@/components/discussions/discussionFormat'
import { confirmDialog } from '@/utils/confirmDialog'
import { logger } from '@/utils/logger'
import CustomerTimelinePill from './CustomerTimelinePill.vue'

interface Props {
  item: CustomerTimelineDiscussionItem
  customerName?: string
  /** 旅程动态模式下隐藏冗余旅程跳转，改标「本旅程」 */
  isJourneyMode?: boolean
  readonly?: boolean
  highlightedPublicId?: string | null
}

const props = withDefaults(defineProps<Props>(), {
  customerName: '',
  isJourneyMode: false,
  readonly: false,
  highlightedPublicId: null,
})

const emit = defineEmits<{
  'view-journey': [journeyPublicId: string]
  'collaborators-granted': [userIds: number[]]
  mutated: []
  deleted: [publicId: string]
}>()

const discussion = computed(() => props.item.discussion)
const isRootHighlighted = computed(() => props.highlightedPublicId === discussion.value.public_id)

const replying = ref(false)
const submittingReply = ref(false)

const editingPublicId = ref<string | null>(null)
const editingContent = ref('')
const savingEdit = ref(false)

const isHistoricalDocSource = computed(() =>
  discussion.value.entity_type === 'CONTRACT' || discussion.value.entity_type === 'OPPORTUNITY',
)

const historicalSourceLabel = computed(() => {
  const badge = discussion.value.source_badge
  if (badge === null || badge === undefined) return ''
  const raw = (badge.label || badge.short_label || '').trim()
  if (raw === '') return ''
  return raw.startsWith('历史来源') ? raw : `历史来源：${raw}`
})

function startEdit(target: DiscussionItem): void {
  editingPublicId.value = target.public_id
  editingContent.value = target.content
}

function cancelEdit(): void {
  editingPublicId.value = null
  editingContent.value = ''
}

async function saveEdit(target: DiscussionItem): Promise<void> {
  const trimmed = editingContent.value.trim()
  if (!trimmed || savingEdit.value) return
  savingEdit.value = true
  try {
    await internalDiscussionApi.update(target.public_id, {
      content: trimmed,
      mentioned_user_ids: target.mentions
        .filter((m) => trimmed.includes(`@${m.name}`))
        .map((m) => m.user_id),
    })
    editingPublicId.value = null
    editingContent.value = ''
    toast.success('讨论已更新')
    emit('mutated')
  } catch (err: unknown) {
    logger.warn('[CustomerTimelineDiscussionCard]', '更新讨论失败', { error: err })
    toast.error('更新失败，请重试')
  } finally {
    savingEdit.value = false
  }
}

async function handleDelete(target: DiscussionItem): Promise<void> {
  const isRoot = target.parent_public_id === null
  const hasReplies = isRoot && target.replies.length > 0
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
    await internalDiscussionApi.remove(target.public_id)
    toast.success('讨论已删除')
    if (isRoot && !hasReplies) {
      emit('deleted', target.public_id)
    }
    emit('mutated')
  } catch (err: unknown) {
    logger.warn('[CustomerTimelineDiscussionCard]', '删除讨论失败', { error: err })
    toast.error('删除失败，请重试')
  }
}

async function handleCreateReply(payload: DiscussionComposerSubmitPayload): Promise<void> {
  submittingReply.value = true
  try {
    const resp = await internalDiscussionApi.create({
      entity_type: discussion.value.entity_type,
      entity_id: discussion.value.entity_id,
      parent_public_id: discussion.value.public_id,
      content: payload.content,
      mentioned_user_ids: payload.mentionedUserIds,
      grant_collaborator_user_ids: payload.grantCollaboratorUserIds,
    })
    replying.value = false
    if (resp.granted_collaborator_user_ids.length > 0) {
      emit('collaborators-granted', resp.granted_collaborator_user_ids)
      toast.success('回复已发送，并已同步添加为客户协作成员（仅查看）')
    } else {
      toast.success('回复已发送')
    }
    emit('mutated')
  } catch (err: unknown) {
    logger.warn('[CustomerTimelineDiscussionCard]', '回复讨论失败', { error: err })
    toast.error('回复失败，请重试')
  } finally {
    submittingReply.value = false
  }
}
</script>

<template>
  <article
    class="flex flex-col gap-2 rounded-lg border border-brand/20 border-l-4 border-l-brand bg-brand/5 p-3 transition-colors"
    :class="{ 'is-highlighted bg-brand/10 ring-2 ring-brand/35': isRootHighlighted }"
    :data-discussion-id="discussion.public_id"
    data-testid="timeline-discussion-card"
  >
    <header class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex min-w-0 flex-wrap items-center gap-2">
        <span class="text-body font-semibold text-foreground">{{ discussion.author.name }}</span>
        <span
          v-if="discussion.author.role_label"
          class="rounded-sm bg-card px-1.5 py-0.5 text-caption text-muted-foreground"
        >
          {{ discussion.author.role_label }}
        </span>
        <Badge variant="status" data-tone="brand" class="font-medium" data-testid="timeline-discussion-internal-badge">
          仅内部
        </Badge>
        <Badge
          v-if="isHistoricalDocSource && historicalSourceLabel !== ''"
          variant="status"
          data-tone="warning"
          class="font-medium"
          data-testid="timeline-discussion-source-badge"
        >
          {{ historicalSourceLabel }}
        </Badge>
        <span
          v-else-if="isJourneyMode && discussion.entity_type === 'DEAL_JOURNEY'"
          class="rounded-sm bg-card px-1.5 py-0.5 text-caption text-muted-foreground"
        >
          本旅程
        </span>
        <CustomerTimelinePill
          v-else-if="!isJourneyMode && item.journey !== null"
          :label="item.journey.name"
          tone="brand"
          capsule
          :interactive="item.journey.status !== 'ARCHIVED'"
          @click="emit('view-journey', item.journey.public_id)"
        />
      </div>

      <time class="shrink-0 text-caption tabular-nums text-muted-foreground" :datetime="discussion.created_time">
        {{ formatDiscussionTime(discussion.created_time) }}<template v-if="discussion.is_edited"> · 已编辑</template>
      </time>
    </header>

    <div v-if="editingPublicId === discussion.public_id" class="flex flex-col gap-2">
      <textarea
        v-model="editingContent"
        rows="2"
        class="w-full resize-y rounded-md border border-border bg-card px-2.5 py-2 text-body text-foreground outline-none focus:border-brand"
        :disabled="savingEdit"
        data-testid="timeline-discussion-edit-textarea"
      />
      <div class="flex justify-end gap-1.5">
        <Button type="button" variant="ghost" size="sm" :disabled="savingEdit" @click="cancelEdit">
          取消
        </Button>
        <Button
          type="button"
          size="sm"
          :disabled="savingEdit || !editingContent.trim()"
          data-testid="timeline-discussion-edit-save"
          @click="saveEdit(discussion)"
        >
          保存
        </Button>
      </div>
    </div>

    <p v-else-if="discussion.is_deleted" class="m-0 text-caption italic text-muted-foreground">
      该讨论已被作者删除
    </p>

    <p v-else class="m-0 whitespace-pre-wrap break-words text-body text-foreground">
      <template
        v-for="(seg, idx) in splitDiscussionContent(discussion.content, discussion.mentions)"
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
      v-if="discussion.replies.length > 0"
      class="flex flex-col gap-1 rounded-md border border-hairline bg-card px-3 py-2"
      data-testid="timeline-discussion-replies"
    >
      <div
        v-for="(reply, rIdx) in discussion.replies"
        :key="reply.public_id"
        :data-discussion-id="reply.public_id"
        class="flex flex-col gap-1 rounded-sm px-1.5 py-1 transition-colors"
        :class="[
          rIdx > 0 ? 'border-t border-hairline pt-2' : '',
          highlightedPublicId === reply.public_id ? 'bg-brand/10' : '',
        ]"
      >
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="text-caption font-semibold text-foreground">
            {{ reply.author.name }}<template v-if="reply.author.role_label">（{{ reply.author.role_label }}）</template>
          </span>
          <span class="whitespace-nowrap text-caption text-muted-foreground">
            {{ formatDiscussionTime(reply.created_time) }}<template v-if="reply.is_edited"> · 已编辑</template>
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
            class="inline-flex cursor-pointer items-center gap-1 rounded-sm border-0 bg-transparent px-1 py-0.5 text-caption text-muted-foreground transition-colors hover:bg-wash-hover hover:text-foreground"
            @click="startEdit(reply)"
          >
            编辑
          </button>
          <button
            v-if="reply.can_delete"
            type="button"
            class="inline-flex cursor-pointer items-center gap-1 rounded-sm border-0 bg-transparent px-1 py-0.5 text-caption text-muted-foreground transition-colors hover:bg-wash-hover hover:text-tone-danger"
            @click="handleDelete(reply)"
          >
            删除
          </button>
        </div>
      </div>
    </div>

    <div
      v-if="!readonly && !discussion.is_deleted && editingPublicId !== discussion.public_id"
      class="flex items-center justify-end gap-3"
    >
      <button
        type="button"
        class="inline-flex cursor-pointer items-center gap-1 rounded-sm border-0 bg-transparent px-1 py-0.5 text-caption text-muted-foreground transition-colors hover:bg-wash-hover hover:text-foreground"
        :data-testid="`timeline-discussion-reply-btn-${discussion.public_id}`"
        @click="replying = !replying"
      >
        <Reply class="size-icon-xs" aria-hidden="true" />
        <span>回复</span>
      </button>
      <button
        v-if="discussion.can_edit"
        type="button"
        class="inline-flex cursor-pointer items-center gap-1 rounded-sm border-0 bg-transparent px-1 py-0.5 text-caption text-muted-foreground transition-colors hover:bg-wash-hover hover:text-foreground"
        :data-testid="`timeline-discussion-edit-btn-${discussion.public_id}`"
        @click="startEdit(discussion)"
      >
        <Pencil class="size-icon-xs" aria-hidden="true" />
        <span>编辑</span>
      </button>
      <button
        v-if="discussion.can_delete"
        type="button"
        class="inline-flex cursor-pointer items-center gap-1 rounded-sm border-0 bg-transparent px-1 py-0.5 text-caption text-muted-foreground transition-colors hover:bg-wash-hover hover:text-tone-danger"
        :data-testid="`timeline-discussion-delete-btn-${discussion.public_id}`"
        @click="handleDelete(discussion)"
      >
        <Trash2 class="size-icon-xs" aria-hidden="true" />
        <span>删除</span>
      </button>
    </div>

    <div v-if="replying && !readonly" class="mt-1">
      <DiscussionComposer
        :entity-type="discussion.entity_type"
        :entity-id="discussion.entity_id"
        :customer-name="props.customerName"
        :placeholder="`回复 ${discussion.author.name}，敲 @ 可提醒其他同事...`"
        submit-label="回复"
        compact
        autofocus
        :submitting="submittingReply"
        @submit="handleCreateReply"
        @cancel="replying = false"
      />
    </div>
  </article>
</template>
