<script setup lang="ts">
import { Eye, FilePenLine, ReceiptText, Trash2 } from 'lucide-vue-next'
import AmountText from '@/components/crmwolf/AmountText.vue'
import ListCard from '@/components/crmwolf/ListCard.vue'
import type { ActionConfig } from '@/components/crmwolf/tableRowActionTypes'
import { Button } from '@/components/ui/button'
import { DetailGroup, DetailRowList, EntityRow } from '@/components/ui/detail-sheet'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import type { PaymentRecordInfo } from '@/api/payment'
import { formatLocalDate } from '@/utils/format'

type PaymentRecordDeletePredicate = (record: PaymentRecordInfo) => boolean

interface Props {
  records: PaymentRecordInfo[]
  canRegister?: boolean
  canDelete?: boolean | PaymentRecordDeletePredicate
  canEditRecord?: (record: PaymentRecordInfo) => boolean
  /**
   * card：ListCard 卡片（合同抽屉、移动端回款计划抽屉）；
   * rows：纸面抽屉行型，自带「回款记录 · N」分组头，登记入口在分组头，行内只留图标操作。
   */
  variant?: 'card' | 'rows'
  /** 行能否点开回款记录详情；并排右栏到回款计划就不再往下点，行只留行内操作 */
  interactive?: boolean | undefined
}

const props = withDefaults(defineProps<Props>(), {
  canRegister: true,
  canDelete: false,
  canEditRecord: () => true,
  variant: 'card',
  interactive: true
})

const emit = defineEmits<{
  register: []
  'record-click': [record: PaymentRecordInfo]
  'edit-record': [record: PaymentRecordInfo]
  'delete-record': [record: PaymentRecordInfo]
  'view-approval': [record: PaymentRecordInfo]
}>()

const formatDate = (dateStr: string | undefined): string => {
  if (dateStr === undefined || dateStr.trim() === '') return '-'
  const date = new Date(dateStr)
  return Number.isNaN(date.getTime()) ? '-' : formatLocalDate(date)
}

const formatCreator = (record: PaymentRecordInfo): string => {
  const creatorName = record.creator_name?.trim()
  return creatorName === undefined || creatorName === '' ? '未知登记人' : creatorName
}

const formatPayer = (record: PaymentRecordInfo): string => {
  const payerName = record.actual_payer_name?.trim()
  return payerName === undefined || payerName === '' ? '-' : payerName
}

const formatInvoiceCount = (record: PaymentRecordInfo): string => {
  const count = record.invoice_application_count ?? 0
  return count > 0 ? `${count} 张发票` : '未关联发票'
}

const formatSub = (record: PaymentRecordInfo): string => {
  const parts = [`登记人：${formatCreator(record)}`, formatInvoiceCount(record)]
  const notes = record.notes?.trim()
  if (notes !== undefined && notes !== '') parts.push(notes)
  return parts.join(' · ')
}

const hasApprovalState = (record: PaymentRecordInfo): boolean => {
  return record.confirmation_status === 'PENDING' || record.approval_id !== undefined || record.approval !== undefined
}

const canDeleteRecord = (record: PaymentRecordInfo): boolean => {
  if (typeof props.canDelete === 'function') return props.canDelete(record)
  return props.canDelete
}

const canEditPaymentRecord = (record: PaymentRecordInfo): boolean => props.canEditRecord(record)

const handleRegister = (): void => {
  emit('register')
}

const handleRecordClick = (record: PaymentRecordInfo): void => {
  emit('record-click', record)
}

const handleEditRecord = (record: PaymentRecordInfo): void => {
  emit('edit-record', record)
}

const handleDeleteRecord = (record: PaymentRecordInfo): void => {
  emit('delete-record', record)
}

const handleViewApproval = (record: PaymentRecordInfo): void => {
  emit('view-approval', record)
}

const recordRowActions = (record: PaymentRecordInfo): ActionConfig[] => [
  { label: '查看审批', icon: Eye, visible: props.interactive && hasApprovalState(record), handler: () => handleViewApproval(record) },
  { id: 'edit', label: '编辑', icon: FilePenLine, visible: canEditPaymentRecord(record), handler: () => handleEditRecord(record) },
  {
    id: 'delete',
    label: '删除',
    icon: Trash2,
    destructive: true,
    separator: true,
    visible: canDeleteRecord(record),
    handler: () => handleDeleteRecord(record)
  }
]
</script>

<template>
  <!-- rows（纸面抽屉）：有记录才出现这一组，登记入口在抽屉底栏；空态不留「暂无」 -->
  <DetailGroup
    v-if="variant === 'rows' && records.length > 0"
    title="回款记录"
    :count="records.length"
    :action-label="canRegister ? '登记回款' : undefined"
    data-testid="payment-record-list"
    :data-record-count="records.length"
    @action="handleRegister"
  >
    <DetailRowList
      plain-rows
      :items="records"
      :row-interactive="interactive"
      @row-click="handleRecordClick"
    >
      <template #empty>
        <div class="flex w-full min-h-10 items-center px-2 text-body text-muted-foreground" role="status">
          暂无回款记录
        </div>
      </template>

      <template #itemMain="{ item }">
        <EntityRow :name="formatPayer(item)" :sub="formatSub(item)">
          <template #badges>
            <StatusBadge type="paymentConfirmation" :status="item.confirmation_status ?? 'PENDING'" />
          </template>
          <template #amount>
            <AmountText :value="item.actual_amount" />
          </template>
          <template #meta>
            <span class="whitespace-nowrap text-caption tabular-nums text-muted-foreground">
              {{ formatDate(item.payment_date) }}
            </span>
          </template>
          <template #actions>
            <Button
              v-if="canEditPaymentRecord(item)"
              variant="ghost"
              size="icon"
              class="h-7 w-7"
              type="button"
              :aria-label="`编辑 ${formatDate(item.payment_date)} 回款记录`"
              @click.stop="handleEditRecord(item)"
            >
              <FilePenLine aria-hidden="true" />
            </Button>
            <Button
              v-if="canDeleteRecord(item)"
              variant="ghost"
              size="icon"
              class="h-7 w-7"
              type="button"
              :aria-label="`删除 ${formatDate(item.payment_date)} 回款记录`"
              @click.stop="handleDeleteRecord(item)"
            >
              <Trash2 class="record-delete-icon" aria-hidden="true" />
            </Button>
            <Button
              v-if="interactive && hasApprovalState(item)"
              variant="ghost"
              size="icon"
              class="h-7 w-7"
              type="button"
              :aria-label="`查看 ${formatDate(item.payment_date)} 回款审批`"
              @click.stop="handleViewApproval(item)"
            >
              <Eye aria-hidden="true" />
            </Button>
          </template>
        </EntityRow>
      </template>
    </DetailRowList>
  </DetailGroup>

  <ListCard
    v-else
    title="回款记录"
    :items="records"
    :row-interactive="interactive"
    empty-text="暂无回款记录"
    :row-actions="recordRowActions"
    data-testid="payment-record-list"
    :data-record-count="records.length"
    @row-click="handleRecordClick"
  >
    <template #headerActions>
      <Button
        v-if="canRegister"
        variant="outline"
        size="sm"
        type="button"
        aria-label="登记回款"
        @click="handleRegister"
      >
        <ReceiptText data-icon="inline-start" aria-hidden="true" />
        登记回款
      </Button>
    </template>

    <template #itemMain="{ item }">
      <div class="record-main">
        <div class="record-title-line">
          <AmountText class="record-amount" :value="item.actual_amount" size="lg" />
          <StatusBadge type="paymentConfirmation" :status="item.confirmation_status ?? 'PENDING'" />
        </div>
        <div class="record-meta-grid" aria-label="回款记录属性">
          <span>回款日期：{{ formatDate(item.payment_date) }}</span>
          <span>实际付款方：{{ item.actual_payer_name || '-' }}</span>
          <span>登记人：{{ formatCreator(item) }}</span>
          <span>{{ formatInvoiceCount(item) }}</span>
        </div>
        <p v-if="item.notes" class="record-notes">{{ item.notes }}</p>
      </div>
    </template>

    <template #itemActions="{ item }">
      <Button
        v-if="canEditPaymentRecord(item)"
        variant="outline"
        size="icon"
        type="button"
        :aria-label="`编辑 ${formatDate(item.payment_date)} 回款记录`"
        @click.stop="handleEditRecord(item)"
      >
        <FilePenLine aria-hidden="true" />
      </Button>
      <Button
        v-if="canDeleteRecord(item)"
        variant="ghost"
        size="icon"
        type="button"
        :aria-label="`删除 ${formatDate(item.payment_date)} 回款记录`"
        @click.stop="handleDeleteRecord(item)"
      >
        <Trash2 class="record-delete-icon" aria-hidden="true" />
      </Button>
      <Button
        v-if="hasApprovalState(item)"
        variant="ghost"
        size="icon"
        type="button"
        :aria-label="`查看 ${formatDate(item.payment_date)} 回款审批`"
        @click.stop="handleViewApproval(item)"
      >
        <Eye aria-hidden="true" />
      </Button>
    </template>
  </ListCard>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.record-main {
  display: flex;
  flex-direction: column;
  gap: $space-2;
  min-width: 0;
}

.record-title-line {
  display: flex;
  align-items: center;
  gap: $space-2;
  flex-wrap: wrap;
}

.record-meta-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: $space-1 $space-3;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  line-height: 20px;

  @media (max-width: $bp-sm - 1) {
    grid-template-columns: 1fr;
  }
}

.record-notes {
  margin: 0;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-body);
  line-height: 20px;
  word-break: break-word;
}

.record-delete-icon {
  color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
}

</style>
