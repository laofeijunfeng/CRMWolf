<script setup lang="ts">
/**
 * ApprovalProgressCard - 详情抽屉里的「审批进度」白卡（电脑端）
 *
 * 状态徽标写在标题旁边，正文是 ApprovalProcessGeneric 的流程轨和可用动作；默认插槽放流程轨上面的说明。
 * `flat` 用在卡片里面（发票的每次重开各有一条审批）：只有标题和内容，不再套一张卡。
 * 手机端各抽屉仍直接放 ApprovalProcessGeneric，徽标留在正文里。
 */
import { computed, ref } from 'vue'
import { CircleCheck } from 'lucide-vue-next'
import ApprovalProcessGeneric from '@/components/ApprovalProcessGeneric.vue'
import ApprovalStatusBadge from '@/components/crmwolf/ApprovalStatusBadge.vue'
import { DetailGroup } from '@/components/ui/detail-sheet'
import type { ApprovalEntityId } from '@/api/approvalGeneric'
import type { ApprovalDetail, EntityType } from '@/schemas/approvalGeneric'

interface Props {
  title?: string
  entityType: EntityType
  entityId: ApprovalEntityId
  canApprove?: boolean
  isSubmitter?: boolean
  allowResubmit?: boolean
  flat?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  title: '审批进度',
  canApprove: false,
  isSubmitter: false,
  allowResubmit: true,
  flat: false,
})

const emit = defineEmits<{
  submitted: []
  approved: []
  rejected: []
  withdrawn: []
  resubmit: []
}>()

const processRef = ref<{ status: ApprovalDetail['status'] | undefined } | null>(null)
const status = computed<ApprovalDetail['status'] | undefined>(() => processRef.value?.status)
</script>

<template>
  <DetailGroup :title="props.title" :icon="props.flat ? undefined : CircleCheck" tone="info" :flat="props.flat">
    <template v-if="status" #titleExtra>
      <ApprovalStatusBadge :status="status" size="small" />
    </template>
    <slot />
    <ApprovalProcessGeneric
      ref="processRef"
      :entity-type="props.entityType"
      :entity-id="props.entityId"
      :can-approve="props.canApprove"
      :is-submitter="props.isSubmitter"
      :allow-resubmit="props.allowResubmit"
      hide-status
      @submitted="emit('submitted')"
      @approved="emit('approved')"
      @rejected="emit('rejected')"
      @withdrawn="emit('withdrawn')"
      @resubmit="emit('resubmit')"
    />
  </DetailGroup>
</template>
