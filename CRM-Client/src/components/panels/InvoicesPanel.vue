<script setup lang="ts">
/**
 * InvoicesPanel.vue - 客户发票面板组件
 *
 * 纸面抽屉骨架：DetailGroup（标题 · 计数 + 入口）+ DetailRowList。
 * 发票抬头每个抬头一张 TitleCard（抽屉内唯一的盒子），字段标签与「复制全部开票信息」
 * 共用 approvalInvoiceBilling 词表；税号 / 电话桌面点击复制。移动端（< 768px）沿用分行皮肤与「···」行菜单。
 * 技术栈：shadcn-vue + base.css 设计令牌
 * 无障碍：所有图标按钮均有 aria-label
 */
import { computed } from 'vue'
import { Plus, Pencil, Trash2, Star, Building2, User, ReceiptText, Download, Loader2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { DetailGroup, DetailRowList, EntityRow, InfoRow, TitleCard } from '@/components/ui/detail-sheet'
import CopyableText from '@/components/crmwolf/CopyableText.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { copyToClipboard } from '@/utils/clipboard'
import { buildInvoiceTitleBillingFields, formatInvoiceTitleCopy, type ApprovalInvoiceBillingField } from '@/utils/approvalInvoiceBilling'
import type { ActionConfig } from '@/components/crmwolf/tableRowActionTypes'
import { StatusBadge } from '@/components/crmwolf'
import type { InvoiceApplicationResponse, InvoiceTitleResponse, InvoiceType, TitleType } from '@/api/invoice'
import { hasDownloadableInvoiceFile } from '@/utils/invoiceDownload'
import type { StatusTone } from '@/utils/statusPresentation'

// ==================== Props & Emits ====================
interface Props {
  customerId: string
  invoiceTitles: InvoiceTitleResponse[]
  invoiceApplications: InvoiceApplicationResponse[]
  downloadingApplicationId?: number | null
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
  downloadingApplicationId: null,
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
// 仅手机分行皮肤沿用打码展示；桌面抬头卡走 CopyableText 全量可复制（Q3）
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

/** 抬头卡右上角标记：企业 · 默认 */
const titleFlag = (invoiceTitle: InvoiceTitleResponse): string =>
  [getTitleTypeInfo(invoiceTitle.title_type).label, invoiceTitle.is_default ? '默认' : null]
    .filter(Boolean)
    .join(' · ')

/** 抬头卡只列字段行；抬头类型与抬头名称已由卡片头承担 */
const TITLE_CARD_HEADER_KEYS: ReadonlySet<string> = new Set(['invoice_title_type', 'invoice_title_text'])

const titleCardFields = (invoiceTitle: InvoiceTitleResponse): ApprovalInvoiceBillingField[] =>
  buildInvoiceTitleBillingFields(invoiceTitle).filter(field => !TITLE_CARD_HEADER_KEYS.has(field.key))

/** 「复制全部开票信息」的对象：默认抬头，没有默认则取第一个 */
const defaultInvoiceTitle = computed<InvoiceTitleResponse | null>(() =>
  props.invoiceTitles.find(invoiceTitle => invoiceTitle.is_default) ?? props.invoiceTitles[0] ?? null)

const handleCopyDefaultTitle = (): void => {
  const invoiceTitle = defaultInvoiceTitle.value
  if (invoiceTitle === null) return
  void copyToClipboard(formatInvoiceTitleCopy(invoiceTitle), '全部开票信息')
}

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
    <!-- 发票抬头：每个抬头一张抬头卡 -->
    <DetailGroup
      v-if="showInvoiceTitles"
      title="开票信息"
      :count="invoiceTitles.length"
      mobile-card
      :action-label="defaultInvoiceTitle ? '复制全部开票信息' : undefined"
      @action="handleCopyDefaultTitle"
    >
      <template v-if="!isMobile && showAddTitle" #headerExtra>
        <Button variant="outline" size="sm" @click="handleAdd">
          <Plus class="w-4 h-4 mr-1" aria-hidden="true" />
          新建抬头
        </Button>
      </template>

      <DetailRowList
        :items="invoiceTitles"
        empty-text="暂无发票抬头"
        :row-actions="invoiceTitleRowActions"
      >
        <template #itemMain="{ item }">
          <TitleCard v-if="!isMobile" :name="item.title" :flag="titleFlag(item)">
            <InfoRow
              v-for="field in titleCardFields(item)"
              :key="field.key"
              :label="field.label"
              :tax="field.key === 'invoice_taxpayer_id'"
            >
              <CopyableText
                v-if="field.key === 'invoice_taxpayer_id' && field.copyValue !== ''"
                :value="field.copyValue"
                label="税号"
              />
              <CopyableText
                v-else-if="field.key === 'invoice_phone' && field.copyValue !== ''"
                :value="field.copyValue"
                label="电话"
                :mono="false"
              />
              <span v-else :class="{ 'font-mono': field.key === 'invoice_bank_account' }">{{ field.displayValue }}</span>
            </InfoRow>
          </TitleCard>
          <div v-else class="flex items-center gap-2 min-w-0">
            <component
              :is="item.title_type === 'COMPANY' ? Building2 : User"
              class="w-4 h-4 shrink-0 text-muted-foreground"
              aria-hidden="true"
            />
            <span class="font-medium text-foreground truncate">{{ item.title }}</span>
          </div>
        </template>

        <!-- 桌面行内操作：悬停 / 聚焦显现 -->
        <template v-if="!isMobile" #itemActions="{ item }">
          <Button
            v-if="showTitleApplyAction"
            variant="ghost"
            size="icon"
            class="h-7 w-7"
            :aria-label="`使用 ${item.title} 申请发票`"
            @click="handleApply(item)"
          >
            <ReceiptText class="w-4 h-4" aria-hidden="true" />
          </Button>
          <Button
            v-if="canSetDefaultTitle && !item.is_default"
            variant="ghost"
            size="icon"
            class="h-7 w-7"
            :aria-label="`将 ${item.title} 设为默认发票抬头`"
            @click="handleSetDefault(item.id)"
          >
            <Star class="w-4 h-4" aria-hidden="true" />
          </Button>
          <Button
            v-if="canEditTitle"
            variant="ghost"
            size="icon"
            class="h-7 w-7"
            :aria-label="`编辑发票抬头 ${item.title}`"
            @click="handleEdit(item)"
          >
            <Pencil class="w-4 h-4" aria-hidden="true" />
          </Button>
          <Button
            v-if="canDeleteTitle"
            variant="ghost"
            size="icon"
            class="h-7 w-7"
            :aria-label="`删除发票抬头 ${item.title}`"
            @click="handleDelete(item.id)"
          >
            <Trash2 class="w-4 h-4" aria-hidden="true" />
          </Button>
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

    <!-- 发票申请 -->
    <DetailGroup
      v-if="showInvoiceApplications"
      title="发票申请"
      :count="invoiceApplications.length"
      mobile-card
      :action-label="showAddApplication ? '申请发票' : undefined"
      @action="handleAddApplication"
    >
      <DetailRowList
        :items="invoiceApplications"
        empty-text="暂无发票申请"
        plain-rows
        :row-actions="invoiceApplicationRowActions"
      >
        <template #itemMain="{ item }">
          <EntityRow v-if="!isMobile" :name="getApplicationCompanyName(item)">
            <!-- 名称 + 类型 · 金额 · 合同 · 申请时间 · 发票号 -->
            <template #name>
              <div class="flex min-w-0 flex-col">
                <span class="truncate text-body font-medium text-foreground">{{ getApplicationCompanyName(item) }}</span>
                <span class="block min-w-0 truncate text-caption text-muted-foreground">
                  <span>{{ getInvoiceTypeLabel(item.invoice_type) }}</span>
                  <span> · {{ formatCurrency(item.invoice_amount) }}</span>
                  <span v-if="item.contract_name"> · {{ item.contract_name }}</span>
                  <span> · 申请于 {{ formatDate(item.created_time) }}</span>
                  <span v-if="item.invoice_number"> · 发票号 {{ item.invoice_number }}</span>
                </span>
              </div>
            </template>
            <template #badges>
              <StatusBadge type="invoiceApplication" :status="item.status" size="small" />
            </template>
            <template v-if="canDownloadApplication(item)" #actions>
              <Tooltip>
                <TooltipTrigger as-child>
                  <Button
                    variant="ghost"
                    size="icon"
                    class="h-7 w-7"
                    :aria-label="`下载发票申请 ${item.application_number} 的发票文件`"
                    :disabled="downloadingApplicationId !== null"
                    @click="handleDownloadApplication(item)"
                  >
                    <Loader2 v-if="downloadingApplicationId === item.id" class="w-4 h-4 animate-spin" aria-hidden="true" />
                    <Download v-else class="w-4 h-4" aria-hidden="true" />
                  </Button>
                </TooltipTrigger>
                <TooltipContent side="top" align="center">下载发票</TooltipContent>
              </Tooltip>
            </template>
          </EntityRow>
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
