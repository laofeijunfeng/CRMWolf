<script setup lang="ts">
/**
 * 移动端（及客户/旅程顶栏 + 菜单）发内部讨论轻量弹窗。
 * 复用 DiscussionComposer（三级 @同事 + 一步加协作成员）。
 */
import { computed, ref, watch } from 'vue'
import { Lock } from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  internalDiscussionApi,
  type AttachableTargetItem,
  type DiscussionEntityType,
  type DiscussionItem,
} from '@/api/internalDiscussion'
import type { DealJourney } from '@/schemas/dealJourney'
import { logger } from '@/utils/logger'
import DiscussionComposer from './DiscussionComposer.vue'
import type { DiscussionComposerExpose, DiscussionComposerSubmitPayload } from './discussionFormat'

interface Props {
  open: boolean
  customerId: string
  customerName?: string
  lockedJourneyId?: string | null
  lockedJourneyName?: string
  journeys?: Pick<DealJourney, 'public_id' | 'name'>[]
  elevated?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  customerName: '',
  lockedJourneyId: null,
  lockedJourneyName: '',
  journeys: () => [],
  elevated: false,
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  created: [item: DiscussionItem]
  'collaborators-granted': [userIds: number[]]
}>()

const composerRef = ref<DiscussionComposerExpose | null>(null)
const submitting = ref(false)

const isJourneyLocked = computed(
  () => props.lockedJourneyId !== null && props.lockedJourneyId !== undefined && props.lockedJourneyId !== '',
)

const entityType = computed<DiscussionEntityType>(() => (isJourneyLocked.value ? 'DEAL_JOURNEY' : 'CUSTOMER'))
const entityId = computed(() => (isJourneyLocked.value ? props.lockedJourneyId ?? '' : props.customerId))

const attachableTargets = computed<AttachableTargetItem[]>(() => {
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

watch(
  () => props.open,
  (isOpen) => {
    if (!isOpen) {
      composerRef.value?.reset()
    }
  },
)

async function handleSubmit(payload: DiscussionComposerSubmitPayload): Promise<void> {
  if (submitting.value) return
  submitting.value = true
  try {
    const resp = await internalDiscussionApi.create({
      entity_type: payload.entityType,
      entity_id: payload.entityId,
      content: payload.content,
      mentioned_user_ids: payload.mentionedUserIds,
      grant_collaborator_user_ids: payload.grantCollaboratorUserIds,
    })
    composerRef.value?.reset()
    if (resp.granted_collaborator_user_ids.length > 0) {
      emit('collaborators-granted', resp.granted_collaborator_user_ids)
      toast.success('讨论已发送，并已同步添加为客户协作成员（仅查看）')
    } else {
      toast.success('内部讨论已发送')
    }
    emit('created', resp.item)
    emit('update:open', false)
  } catch (err: unknown) {
    logger.warn('[DiscussionCreateDialog]', '发送内部讨论失败', { error: err })
    toast.error('发送失败，请重试')
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <Dialog :open="open" @update:open="emit('update:open', $event)">
    <DialogContent
      size="md"
      v-bind="elevated === true ? { elevated: true } : {}"
      class="overflow-visible"
      data-testid="discussion-create-dialog"
    >
      <DialogHeader>
        <DialogTitle>发内部讨论</DialogTitle>
        <DialogDescription class="flex items-center gap-1.5">
          <Lock class="size-icon-xs shrink-0 text-brand" aria-hidden="true" />
          <span>仅内部同事可见，不计入客户跟进评分与触达时间</span>
        </DialogDescription>
      </DialogHeader>

      <div
        v-if="isJourneyLocked"
        class="tone-surface inline-flex items-center gap-1.5 self-start rounded-md px-2.5 py-1 text-caption font-medium"
        data-tone="brand"
      >
        <span>自动关联：{{ lockedJourneyName || '本业务旅程' }}</span>
      </div>

      <DiscussionComposer
        ref="composerRef"
        :entity-type="entityType"
        :entity-id="entityId"
        :customer-name="props.customerName"
        :attachable-targets="attachableTargets"
        :placeholder="isJourneyLocked ? '围绕本旅程发内部讨论，敲 @ 提醒同事...' : '发内部讨论，敲 @ 提醒同事...'"
        submit-label="发送内部讨论"
        autofocus
        :submitting="submitting"
        @submit="handleSubmit"
      />
    </DialogContent>
  </Dialog>
</template>
