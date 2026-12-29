<script setup lang="ts">
import { computed, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { ShieldAlert } from 'lucide-vue-next'
import { Badge } from '@/components/ui/badge'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { internalDiscussionApi } from '@/api/internalDiscussion'
import { useInternalDiscussionInboxStore } from '@/stores/internalDiscussionInbox'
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

const inboxStore = useInternalDiscussionInboxStore()
const { redactedDialogOpen, redactedThread, redactedDiscussionPublicId } = storeToRefs(inboxStore)

const composerRef = ref<DiscussionComposerExpose | null>(null)
const submitting = ref(false)

const isOpen = computed({
  get: () => redactedDialogOpen.value,
  set: (val: boolean) => {
    if (!val) inboxStore.closeRedactedDialog()
  },
})

async function handleReplySubmit(payload: DiscussionComposerSubmitPayload): Promise<void> {
  const publicId = redactedDiscussionPublicId.value ?? redactedThread.value?.root_discussion_public_id
  if (publicId === undefined || publicId === null || publicId === '' || submitting.value) return
  submitting.value = true
  try {
    const resp = await internalDiscussionApi.createRedactedReply(publicId, {
      content: payload.content,
      mentioned_user_ids: payload.mentionedUserIds,
    })
    inboxStore.updateRedactedThread(resp.thread)
    void inboxStore.fetchInbox().catch(() => undefined)
    composerRef.value?.reset()
    toast.success('已回复并自动消项')
    inboxStore.closeRedactedDialog()
  } catch (err: unknown) {
    logger.warn('[RedactedDiscussionDialog]', '脱敏回复提交失败', { error: err })
    toast.error('回复失败，请稍后重试')
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <Dialog v-model:open="isOpen">
    <DialogContent
      size="sm"
      elevated
      data-testid="redacted-discussion-dialog"
    >
      <DialogHeader>
        <div class="flex items-center gap-2">
          <DialogTitle>协作讨论回复</DialogTitle>
          <Badge variant="status" data-tone="warning" class="font-medium">
            脱敏直达
          </Badge>
        </div>
        <DialogDescription v-if="redactedThread" class="flex flex-wrap items-center gap-1.5">
          <span>所属客户：{{ redactedThread.customer_name }}</span>
          <span>·</span>
          <span>{{ redactedThread.entity_type_label }}讨论</span>
        </DialogDescription>
      </DialogHeader>

      <div v-if="redactedThread" class="flex flex-col gap-3">
        <div
          class="tone-surface flex items-center gap-2 rounded-md px-3 py-2 text-caption"
          data-tone="warning"
        >
          <ShieldAlert class="size-icon-sm shrink-0" aria-hidden="true" />
          <span>{{ redactedThread.scope_notice }}</span>
        </div>

        <div class="flex max-h-[44vh] flex-col gap-2 overflow-y-auto pr-0.5">
          <div
            class="flex flex-col gap-1.5 rounded-lg border px-3 py-2.5"
            :class="
              redactedThread.root.public_id === redactedThread.target_discussion_public_id
                ? 'border-brand/50 bg-brand/5'
                : 'border-hairline bg-card'
            "
          >
            <div class="flex flex-wrap items-center gap-1.5">
              <span
                class="tone-surface inline-flex size-6 shrink-0 items-center justify-center rounded-pill text-caption font-semibold"
                :data-tone="avatarToneForUser(redactedThread.root.author.id)"
              >
                {{ avatarInitialForName(redactedThread.root.author.name) }}
              </span>
              <span class="text-body font-semibold text-foreground">
                {{ redactedThread.root.author.name }}
              </span>
              <span
                v-if="redactedThread.root.author.role_label"
                class="rounded-sm bg-surface-inset px-1.5 py-0.5 text-caption text-muted-foreground"
              >
                {{ redactedThread.root.author.role_label }}
              </span>
              <span class="ml-auto text-caption text-muted-foreground">
                {{ formatDiscussionTime(redactedThread.root.created_time) }}
              </span>
            </div>

            <p v-if="redactedThread.root.is_deleted" class="m-0 text-caption italic text-muted-foreground">
              该讨论已被作者删除
            </p>
            <p v-else class="m-0 whitespace-pre-wrap break-words text-body text-foreground">
              <template
                v-for="(seg, idx) in splitDiscussionContent(
                  redactedThread.root.content,
                  redactedThread.root.mentions,
                )"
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
          </div>

          <div
            v-if="redactedThread.replies.length > 0"
            class="flex flex-col gap-1.5 rounded-md bg-surface-inset px-2.5 py-2"
          >
            <div
              v-for="(reply, rIdx) in redactedThread.replies"
              :key="reply.public_id"
              class="flex flex-col gap-1 rounded-sm px-1.5 py-1"
              :class="[
                rIdx > 0 ? 'border-t border-hairline pt-2' : '',
                reply.public_id === redactedThread.target_discussion_public_id ? 'bg-brand/10' : '',
              ]"
            >
              <div class="flex flex-wrap items-center gap-1.5">
                <span class="text-body font-semibold text-foreground">{{ reply.author.name }}</span>
                <span
                  v-if="reply.author.role_label"
                  class="rounded-sm bg-card px-1.5 py-0.5 text-caption text-muted-foreground"
                >
                  {{ reply.author.role_label }}
                </span>
                <span class="ml-auto text-caption text-muted-foreground">
                  {{ formatDiscussionTime(reply.created_time) }}
                </span>
              </div>
              <p class="m-0 whitespace-pre-wrap break-words text-body text-foreground">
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
            </div>
          </div>
        </div>

        <DiscussionComposer
          v-if="!redactedThread.root.is_deleted"
          ref="composerRef"
          :entity-type="redactedThread.entity_type"
          :entity-id="redactedThread.root_discussion_public_id"
          :customer-name="redactedThread.customer_name"
          mode="redacted"
          :redacted-candidates="redactedThread.mention_candidates"
          placeholder="输入回复内容，将实时同步回原单据并自动消项..."
          submit-label="发送回复并消项"
          :submitting="submitting"
          @submit="handleReplySubmit"
        />
      </div>
    </DialogContent>
  </Dialog>
</template>
