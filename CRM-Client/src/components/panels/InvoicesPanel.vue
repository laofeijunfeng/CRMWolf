<script setup lang="ts">
/**
 * InvoicesPanel.vue - 「开票信息」卡片（客户详情）与「发票」卡片（业务旅程）
 *
 * 桌面：一行一个抬头——名称 + 企业 / 默认徽标，第二行税号、开户行、账号、电话、地址逐项点一下复制，行尾「复制全部」；
 * 一行一张发票——号码 + 状态 + 抬头，行尾金额与「下载发票」（已重开时下载当前有效的新发票）。
 * 「复制全部」的字段标签与审批中心共用 approvalInvoiceBilling 词表。移动端（< 768px）沿用分行皮肤与「···」行菜单。
 */
import { Building2, Copy, Download, Pencil, Plus, ReceiptText, Star, Trash2, User } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { DetailGroup, DetailIconButton, DetailRecordRow, DetailRowList, type DetailGroupState, type DetailTone } from '@/components/ui/detail-sheet'
import CopyableText from '@/components/crmwolf/CopyableText.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { copyToClipboard } from '@/utils/clipboard'
import { formatInvoiceTitleCopy } from '@/utils/approvalInvoiceBilling'
import type { ActionConfig } from '@/components/crmwolf/tableRowActionTypes'
import { StatusBadge } from '@/components/crmwolf'
import type { InvoiceApplicationResponse, InvoiceTitleResponse, InvoiceType, TitleType } from '@/api/invoice'
import { hasDownloadableInvoiceFile } from '@/utils/invoiceDownload'
import { getStatusPresentation, type StatusTone } from '@/utils/statusPresentation'

// ==================== Props & Emits ====================
interface Props {
  customerId: string
  invoiceTitles: InvoiceTitleResponse[]
  invoiceApplications: InvoiceApplicationResponse[]
  state?: DetailGroupState
  downloadingApplicationId?: number | null
  /** 右栏正打开的那张发票（桌面行高亮） */
  activeApplicationId?: number | string | null
  showInvoiceTitles?: boolean
  showInvoiceApplications?: boolean
  showAddTitle?: boolean
  showAddApplication?: boolean
  showTitleApplyAction?: boolean
  canEditTitle?: boolean
  canDeleteTitle?: boolean
  canSetDefaultTitle?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  state: 'ready',
  downloadingApplicationId: null,
  activeApplicationId: null,
  showInvoiceTitles: true,
  showInvoiceApplications: true,
  showAddTitle: true,
  showAddApplication: false,
  showTitleApplyAction: true,
  canEditTitle: true,
  canDeleteTitle: true,
  canSetDefaultTitle: true
})

const emit = defineEmits<{
  'add': []
  'add-application': []
  'edit': [invoiceTitle: InvoiceTitleResponse]
  'delete': [titleId: number]
  'set-default': [titleId: number]
  'apply': [invoiceTitle: InvoiceTitleResponse]
  'download-application': [application: InvoiceApplicationResponse]
  'view-application': [application: InvoiceApplicationResponse]
  'retry': []
}>()

const isMobile = useMobileViewport()

// ==================== Methods ====================
const handleAdd = (): void => {
  emit('add')
}

const handleAddApplication = (): void => {
  emit('add-application')
}

const handleEdit = (invoiceTitle: InvoiceTitleResponse): void => {
  emit('edit', invoiceTitle)
}

const handleDelete = (titleId: number): void => {
  emit('delete', titleId)
}

const handleSetDefault = (titleId: number): void => {
  emit('set-default', titleId)
}

const handleApply = (invoiceTitle: InvoiceTitleResponse): void => {
  emit('apply', invoiceTitle)
}

const handleDownloadApplication = (application: InvoiceApplicationResponse): void => {
  emit('download-application', application)
}

const invoiceTitleRowActions = (invoiceTitle: InvoiceTitleResponse): ActionConfig[] => [
  {
    id: 'create-invoice',
    label: '申请发票',
    icon: ReceiptText,
    visible: props.showTitleApplyAction,
    handler: () => handleApply(invoiceTitle)
  },
  {
    label: '设为默认',
    icon: Star,
    visible: props.canSetDefaultTitle && !invoiceTitle.is_default,
    handler: () => handleSetDefault(invoiceTitle.id)
  },
  { id: 'edit', label: '编辑', icon: Pencil, visible: props.canEditTitle, handler: () => handleEdit(invoiceTitle) },
  {
    id: 'delete',
    label: '删除',
    icon: Trash2,
    destructive: true,
    separator: true,
    visible: props.canDeleteTitle,
    handler: () => handleDelete(invoiceTitle.id)
  }
]

const invoiceApplicationRowActions = (application: InvoiceApplicationResponse): ActionConfig[] => [
  {
    id: 'download',
    label: '下载发票',
    icon: Download,
    visible: canDownloadApplication(application),
    disabled: props.downloadingApplicationId !== null,
    handler: () => handleDownloadApplication(application)
  }
]

// Get title type label and icon
// 仅手机分行皮肤沿用打码展示；桌面税号全量可复制
const maskTaxId = (taxId: string): string => {
  if (taxId.length <= 8) return taxId
  return `${taxId.slice(0, 4)}****${taxId.slice(-4)}`
}

const getTitleTypeInfo = (type: TitleType): { label: string; tone: StatusTone } => {
  const typeMap: Record<TitleType, { label: string; tone: StatusTone }> = {
    COMPANY: { label: '企业', tone: 'info' },
    PERSONAL: { label: '个人', tone: 'neutral' }
  }
  return typeMap[type] ?? { label: type, tone: 'neutral' }
}

const handleCopyTitle = (invoiceTitle: InvoiceTitleResponse): void => {
  void copyToClipboard(formatInvoiceTitleCopy(invoiceTitle), '全部开票信息')
}

/** 桌面发票行：已开票的用发票号码，没开出来的用申请单号 */
const applicationName = (application: InvoiceApplicationResponse): string => {
  const invoiceNumber = (application.current_invoice_number ?? application.invoice_number)?.trim() ?? ''
  return invoiceNumber === '' ? application.application_number : invoiceNumber
}

const applicationTone = (application: InvoiceApplicationResponse): DetailTone =>
  getStatusPresentation('invoiceApplication', application.status).tone

const getInvoiceTypeLabel = (type: InvoiceType): string => {
  const typeMap: Record<InvoiceType, string> = {
    VAT_SPECIAL: '增值税专用发票',
    VAT_NORMAL: '增值税普通发票'
  }
  return typeMap[type] ?? type
}

const canDownloadApplication = hasDownloadableInvoiceFile

const getApplicationCompanyName = (application: InvoiceApplicationResponse): string => {
  const customerName = application.customer_name?.trim()
  if (customerName !== undefined && customerName !== '') {
    return customerName
  }
  return application.invoice_title_text
}

const formatCurrency = (value: string): string => {
  const amount = Number(value)
  if (!Number.isFinite(amount)) return '-'
  return amount.toLocaleString('zh-CN', {
    style: 'currency',
    currency: 'CNY',
    minimumFractionDigits: 2,
    maximumFractionDigits: 2
  })
}

const formatDate = (value: string | null): string => {
  if (value === null || value.trim() === '') return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '-'
  return date.toLocaleDateString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit'
  })
}
</script>

<template>
  <div class="invoices-panel">
    <DetailGroup
      v-if="showInvoiceTitles"
      title="开票信息"
      :count="invoiceTitles.length"
      :icon="ReceiptText"
      tone="warning"
      :state="state"
      mobile-card
      empty-text="还没有开票信息"
      :action-label="showAddTitle ? '添加开票信息' : undefined"
      :action-icon="Plus"
      @action="handleAdd"
      @retry="emit('retry')"
    >
      <DetailRowList
        :items="invoiceTitles"
        empty-text="还没有开票信息"
        unit="条开票信息"
        :row-actions="invoiceTitleRowActions"
      >
        <template #itemMain="{ item }">
          <DetailRecordRow
            v-if="!isMobile"
            :name="item.title"
            :icon="ReceiptText"
            :tone="item.is_default ? 'warning' : 'neutral'"
          >
            <template #badges>
              <Badge variant="status" data-tone="neutral">{{ getTitleTypeInfo(item.title_type).label }}</Badge>
              <Badge v-if="item.is_default" variant="status" data-tone="brand">默认</Badge>
            </template>
            <template v-if="item.taxpayer_id || item.bank_name || item.bank_account || item.phone || item.address" #sub>
              <CopyableText v-if="item.taxpayer_id" variant="chip" prefix="税号" :value="item.taxpayer_id" label="税号" />
              <CopyableText v-if="item.bank_name" variant="chip" :mono="false" :value="item.bank_name" label="开户银行" />
              <CopyableText v-if="item.bank_account" variant="chip" :value="item.bank_account" label="银行账号" />
              <CopyableText v-if="item.phone" variant="chip" prefix="电话" :value="item.phone" label="电话" />
              <CopyableText v-if="item.address" variant="chip" :mono="false" prefix="地址" :value="item.address" label="地址" />
            </template>
            <template #actions>
              <Button
                type="button"
                :variant="item.is_default ? 'soft' : 'outline'"
                size="sm"
                :class="item.is_default ? undefined : 'bg-card'"
                :aria-label="`复制 ${item.title} 的全部开票信息`"
                @click="handleCopyTitle(item)"
              >
                <Copy aria-hidden="true" />
                复制全部
              </Button>
              <DetailIconButton
                v-if="showTitleApplyAction"
                :icon="ReceiptText"
                :label="`使用 ${item.title} 申请发票`"
                tip="申请发票"
                @click="handleApply(item)"
              />
              <DetailIconButton
                v-if="canSetDefaultTitle && !item.is_default"
                :icon="Star"
                :label="`将 ${item.title} 设为默认发票抬头`"
                tip="设为默认"
                @click="handleSetDefault(item.id)"
              />
              <DetailIconButton v-if="canEditTitle" :icon="Pencil" :label="`编辑发票抬头 ${item.title}`" tip="编辑" @click="handleEdit(item)" />
              <DetailIconButton v-if="canDeleteTitle" :icon="Trash2" :label="`删除发票抬头 ${item.title}`" tip="删除" @click="handleDelete(item.id)" />
            </template>
          </DetailRecordRow>
          <div v-else class="flex items-center gap-2 min-w-0">
            <component
              :is="item.title_type === 'COMPANY' ? Building2 : User"
              class="w-4 h-4 shrink-0 text-muted-foreground"
              aria-hidden="true"
            />
            <span class="font-medium text-foreground truncate">{{ item.title }}</span>
          </div>
        </template>

        <!-- 移动端沿用分行皮肤 -->
        <template v-if="isMobile" #itemMeta="{ item }">
          <span>税号: </span>
          <span class="font-mono">{{ maskTaxId(item.taxpayer_id) }}</span>
          <span v-if="item.bank_name"> · {{ item.bank_name }}</span>
          <span v-if="item.bank_account"> · {{ item.bank_account }}</span>
          <span v-if="item.phone"> · {{ item.phone }}</span>
          <span v-if="item.address"> · {{ item.address }}</span>
        </template>

        <template v-if="isMobile" #itemBadges="{ item }">
          <Badge variant="status" :data-tone="getTitleTypeInfo(item.title_type).tone" class="text-xs">
            {{ getTitleTypeInfo(item.title_type).label }}
          </Badge>
          <Badge v-if="item.is_default" variant="secondary" class="text-xs">
            <Star class="w-3 h-3 mr-1" aria-hidden="true" />
            默认
          </Badge>
        </template>
      </DetailRowList>
    </DetailGroup>

    <DetailGroup
      v-if="showInvoiceApplications"
      :title="isMobile ? '发票申请' : '发票'"
      :count="invoiceApplications.length"
      :icon="ReceiptText"
      tone="warning"
      :state="state"
      mobile-card
      empty-text="还没有发票申请"
      :action-label="showAddApplication ? '添加发票' : undefined"
      :action-icon="Plus"
      @action="handleAddApplication"
      @retry="emit('retry')"
    >
      <DetailRowList
        :items="invoiceApplications"
        empty-text="还没有发票申请"
        unit="张发票"
        :row-interactive="!isMobile"
        :highlighted-item-id="activeApplicationId"
        :row-actions="invoiceApplicationRowActions"
        @row-click="emit('view-application', $event)"
      >
        <template #itemMain="{ item }">
          <DetailRecordRow
            v-if="!isMobile"
            :name="applicationName(item)"
            mono
            :sub="item.invoice_title_text || getApplicationCompanyName(item)"
            :icon="ReceiptText"
            :tone="applicationTone(item)"
            :amount="formatCurrency(item.invoice_amount)"
            chevron
          >
            <template #badges>
              <StatusBadge type="invoiceApplication" :status="item.status" size="small" />
            </template>
            <template v-if="canDownloadApplication(item)" #actions>
              <Button
                type="button"
                variant="soft"
                size="sm"
                :aria-label="`下载发票 ${applicationName(item)}`"
                :loading="downloadingApplicationId === item.id"
                :disabled="downloadingApplicationId !== null"
                @click="handleDownloadApplication(item)"
              >
                <Download aria-hidden="true" />
                下载发票
              </Button>
            </template>
          </DetailRecordRow>
          <div v-else class="invoice-application-main">
            <span class="invoice-application-title">{{ getApplicationCompanyName(item) }}</span>
          </div>
        </template>

        <!-- 移动端沿用分行皮肤 -->
        <template v-if="isMobile" #itemMeta="{ item }">
          <span>{{ getInvoiceTypeLabel(item.invoice_type) }}</span>
          <span> · {{ formatCurrency(item.invoice_amount) }}</span>
          <span v-if="item.contract_name"> · {{ item.contract_name }}</span>
          <span> · 申请于 {{ formatDate(item.created_time) }}</span>
          <span v-if="item.invoice_number"> · 发票号 {{ item.invoice_number }}</span>
        </template>

        <template v-if="isMobile" #itemBadges="{ item }">
          <StatusBadge type="invoiceApplication" :status="item.status" size="small" />
        </template>
      </DetailRowList>
    </DetailGroup>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

// 根元素只为承载宿主的 v-show：桌面不生成盒子，分组直接参与宿主列的排布；
// 移动端恢复成列容器，两张卡片之间保持原有的移动端分组间距
.invoices-panel {
  display: contents;

  @media (max-width: $bp-sm - 1) {
    display: flex;
    flex-direction: column;
    gap: var(--mobile-section-gap);
  }
}


.invoice-application-main {
  display: flex;
  align-items: center;
  gap: $space-2;
  min-width: 0;
}

.invoice-application-title {
  min-width: 0;
  overflow: hidden;
  color: hsl(var(--foreground));
  font-weight: 500;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
