<script setup lang="ts">
/**
 * JourneyPaymentRecordsPanel - 业务旅程里的「回款记录」卡片（电脑端）
 *
 * 各期回款计划下的记录摊平成一张表，最新收到的在前：期次名称 + 确认状态，第二行回款日期 · 实付方，行尾金额；
 * 有凭证的行尾直接「预览凭证」，点行在右栏打开回款记录详情。登记入口在上面的「回款计划」行尾。
 */
import { computed, ref } from 'vue'
import { CircleCheck, Eye, Wallet } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { DetailGroup, DetailRecordRow, DetailRowList, type DetailGroupState } from '@/components/ui/detail-sheet'
import FilePreviewDialog from '@/components/crmwolf/FilePreviewDialog.vue'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import type { PaymentPlanResponse, PaymentRecordInfo } from '@/api/payment'
import type { FileAttachmentItem } from '@/types/fileAttachment'
import { formatCurrency, formatLocalDate } from '@/utils/format'
import { resolvePaymentProofFile } from '@/utils/paymentProof'
import { getStatusPresentation } from '@/utils/statusPresentation'

interface Props {
  plans: PaymentPlanResponse[]
  loading?: boolean
  /** 右栏正打开的那条记录（行高亮） */
  activeRecordId?: number | null
}

interface RecordRow {
  id: number
  record: PaymentRecordInfo
  plan: PaymentPlanResponse
  name: string
  meta: string
  status: string
  proof: FileAttachmentItem | null
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
  activeRecordId: null,
})

const emit = defineEmits<{
  view: [record: PaymentRecordInfo, plan: PaymentPlanResponse]
}>()

const paidAt = (record: PaymentRecordInfo): number => {
  const time = new Date(record.payment_date).getTime()
  return Number.isNaN(time) ? 0 : time
}

const recordMeta = (record: PaymentRecordInfo): string => {
  const date = paidAt(record) === 0 ? '-' : formatLocalDate(new Date(record.payment_date))
  const payer = record.actual_payer_name?.trim() ?? ''
  return payer === '' ? date : `${date} · ${payer}`
}

const rows = computed<RecordRow[]>(() => props.plans
  .flatMap(plan => plan.payment_records.map((record): RecordRow => ({
    id: record.id,
    record,
    plan,
    name: plan.stage_name.trim() !== '' ? plan.stage_name : '回款记录',
    meta: recordMeta(record),
    status: record.confirmation_status ?? 'PENDING',
    proof: resolvePaymentProofFile(record.proof_attachment),
  })))
  .sort((a, b) => paidAt(b.record) - paidAt(a.record) || b.id - a.id))

const state = computed<DetailGroupState>(() => (props.loading && rows.value.length === 0 ? 'loading' : 'ready'))

const previewFile = ref<FileAttachmentItem | null>(null)
const previewOpen = ref(false)
const openPreview = (file: FileAttachmentItem): void => {
  previewFile.value = file
  previewOpen.value = true
}
</script>

<template>
  <DetailGroup title="回款记录" :count="rows.length" :icon="Wallet" tone="success" :state="state" empty-text="还没有回款记录">
    <DetailRowList
      :items="rows"
      unit="条回款记录"
      :loading="loading"
      row-interactive
      :highlighted-item-id="activeRecordId"
      @row-click="emit('view', $event.record, $event.plan)"
    >
      <template #itemMain="{ item }">
        <DetailRecordRow
          :name="item.name"
          :sub="item.meta"
          :icon="item.status === 'CONFIRMED' ? CircleCheck : Wallet"
          :tone="getStatusPresentation('paymentConfirmation', item.status).tone"
          :amount="formatCurrency(item.record.actual_amount)"
          chevron
        >
          <template #badges>
            <StatusBadge type="paymentConfirmation" :status="item.status" size="small" />
          </template>
          <template v-if="item.proof" #actions>
            <Button type="button" variant="soft" size="sm" :aria-label="`预览凭证 ${item.name} ${item.meta}`" @click="openPreview(item.proof)">
              <Eye aria-hidden="true" />
              预览凭证
            </Button>
          </template>
        </DetailRecordRow>
      </template>
    </DetailRowList>
    <FilePreviewDialog v-model:open="previewOpen" :file="previewFile" :allow-download="false" allow-open-in-new-tab />
  </DetailGroup>
</template>
