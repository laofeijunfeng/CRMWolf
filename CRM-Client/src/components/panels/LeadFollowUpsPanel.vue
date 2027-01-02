<script setup lang="ts">
/**
 * LeadFollowUpsPanel.vue - 线索「跟进记录」卡片（电脑端）
 *
 * 最新一条在最上面，默认两条、其余原地展开；内容是行名称，第二行写全方式、跟进人、时间和下次安排。
 * 自己记的才能删。手机端沿用 FollowUpList（按时间正序，打开时滚到最新一条）。
 */
import { computed } from 'vue'
import { MessageSquare, Plus, Trash2 } from 'lucide-vue-next'
import {
  DetailGroup,
  DetailIconButton,
  DetailRecordRow,
  DetailRowList,
  type DetailTone,
} from '@/components/ui/detail-sheet'
import ClampedText from '@/components/crmwolf/ClampedText.vue'
import type { LeadFollowUp } from '@/api/lead'
import { getActivityMethodIcon, getActivityPrimaryContent } from '@/utils/activityPrimaryContent'
import { stripInternalActionIds } from '@/utils/activityMarkdown'
import { confirmDialog } from '@/utils/confirmDialog'

interface Props {
  /** 接口按时间正序返回 */
  followUps: LeadFollowUp[]
  currentUserId: string
  formatTime: (value: string) => string
}

const props = defineProps<Props>()

const emit = defineEmits<{
  add: []
  delete: [followUp: LeadFollowUp]
}>()

const METHOD_TONES: Record<string, DetailTone> = {
  电话: 'brand',
  微信: 'success',
  拜访: 'warning',
  邮件: 'info',
}

const newestFirst = computed<LeadFollowUp[]>(() => [...props.followUps].reverse())

const describeFollowUp = (followUp: LeadFollowUp): string => {
  const parts = [followUp.method, followUp.creator_info?.name ?? '系统', props.formatTime(followUp.created_time)]
  const nextTime = followUp.next_follow_time ?? ''
  const nextAction = stripInternalActionIds(followUp.next_action).trim()
  if (nextTime !== '') parts.push(`下次 ${props.formatTime(nextTime).slice(0, 10)}`)
  if (nextAction !== '') parts.push(nextAction)
  return parts.join(' · ')
}

const handleDelete = async (followUp: LeadFollowUp): Promise<void> => {
  const content = getActivityPrimaryContent(followUp)
  const confirmed = await confirmDialog(
    `确定删除跟进记录吗？${followUp.method}，“${content.slice(0, 40)}${content.length > 40 ? '…' : ''}”。删除后无法恢复。`,
    '删除跟进记录',
    { variant: 'destructive', confirmText: '删除' },
  )
  if (confirmed) emit('delete', followUp)
}
</script>

<template>
  <DetailGroup
    title="跟进记录"
    :icon="MessageSquare"
    tone="brand"
    :count="followUps.length"
    empty-text="还没有跟进记录"
    action-label="添加跟进"
    :action-icon="Plus"
    @action="emit('add')"
  >
    <DetailRowList :items="newestFirst" unit="条跟进记录">
      <template #itemMain="{ item }">
        <DetailRecordRow
          :icon="getActivityMethodIcon(item)"
          :tone="METHOD_TONES[item.method] ?? 'neutral'"
          :sub="describeFollowUp(item)"
        >
          <template #name>
            <ClampedText class="font-semibold text-foreground" :text="getActivityPrimaryContent(item)" />
          </template>
          <template v-if="item.creator_id === currentUserId" #actions>
            <DetailIconButton
              :icon="Trash2"
              tip="删除"
              :label="`删除 ${formatTime(item.created_time)} 的跟进记录`"
              @click="handleDelete(item)"
            />
          </template>
        </DetailRecordRow>
      </template>
    </DetailRowList>
  </DetailGroup>
</template>
