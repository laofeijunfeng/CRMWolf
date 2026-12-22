<script setup lang="ts">
/**
 * ApprovalRecordRows - 审批记录的纸面事件行（审批中心详情）
 *
 * 和抽屉里的紧凑进度点同一套叫法：标题「节点 · 通过 / 驳回」「提交申请」，时间列两行（日期 / 时分），
 * 署名与驳回理由作正文；待处理的当前节点排在最后。不用竖向步骤条——纸面抽屉里只有行和发丝线。
 */
import { computed } from 'vue'
import { EventRow } from '@/components/ui/detail-sheet'
import type { ApprovalCcDelivery, ApprovalRecord } from '@/schemas/approvalGeneric'
import { approvalTimelineRows } from './approvalRecordPresent'

interface Props {
  records: readonly ApprovalRecord[]
  ccDeliveries?: readonly ApprovalCcDelivery[] | undefined
  currentNodeName?: string | undefined
  isPending?: boolean | undefined
}

const props = withDefaults(defineProps<Props>(), {
  ccDeliveries: () => [],
  currentNodeName: '',
  isPending: false,
})

const rows = computed(() => approvalTimelineRows(props.records, props.ccDeliveries))
const showCurrentNode = computed<boolean>(() => props.isPending && props.currentNodeName.trim() !== '')
</script>

<template>
  <div class="approval-record-rows" role="list" aria-label="审批记录">
    <EventRow v-for="row in rows" :key="row.key" role="listitem">
      <template #time>
        <span class="approval-record-rows__time">{{ row.time.slice(0, 10) }}<br>{{ row.time.slice(11) }}</span>
      </template>
      <template #title>
        <span class="approval-record-rows__title">{{ row.title }}</span>
      </template>
      <template v-if="row.byline !== '' || row.comment !== ''" #content>
        <p class="approval-record-rows__byline">
          <span v-if="row.byline !== ''">{{ row.byline }}</span><span v-if="row.byline !== '' && row.comment !== ''"> · </span><span v-if="row.comment !== ''">{{ row.comment }}</span>
        </p>
      </template>
    </EventRow>
    <EventRow v-if="showCurrentNode" role="listitem">
      <template #time>
        <span class="approval-record-rows__time">当前</span>
      </template>
      <template #title>
        <span class="approval-record-rows__title">{{ currentNodeName }} · 待处理</span>
      </template>
      <template #content>
        <p class="approval-record-rows__byline">当前节点</p>
      </template>
    </EventRow>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.approval-record-rows__time {
  display: inline-block;
  font-variant-numeric: tabular-nums;
  line-height: var(--line-height-caption);
}

.approval-record-rows__title {
  min-width: 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 500;
  color: hsl(var(--foreground));
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.approval-record-rows__byline {
  margin: 0;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  color: hsl(var(--muted-foreground));
  overflow-wrap: anywhere;
}
</style>
