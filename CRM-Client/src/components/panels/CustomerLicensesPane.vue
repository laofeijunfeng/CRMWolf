<script setup lang="ts">
/**
 * CustomerLicensesPane - 客户授权的纸面清单（客户信息右栏，和联系人同一套表结构）
 *
 * 一个产品一行：产品 / 类型 / 状态 / 到期（倒计时 + 到期日）/ 人数 · 签发 / 续费商机 / 操作。
 * 点行原地展开这个产品的 License 申请记录（CustomerLicenseRecords，同一时间只展开一个）；
 * 行尾「发起续费」只在可续费时出现。排序沿用后端（已过期最前，其余按剩余天数）。
 */
import { computed, ref } from 'vue'
import { ChevronDown, Pencil, RefreshCw } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { PaperList, type PaperColumn } from '@/components/ui/detail-sheet'
import licenseApplicationApi, { type LicenseApplicationResponse } from '@/api/licenseApplication'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import {
  LICENSE_STATUS_LABELS,
  isPermanentLicense,
  licenseAttention,
  licenseCardStatus,
  licenseCountdownText,
  licenseExpiryNote,
  licenseProductName,
  type CustomerDetailLicenseItem,
} from '@/utils/licenseStatus'
import CustomerLicenseRecords from './CustomerLicenseRecords.vue'

const UNSPECIFIED_KEY = 'unspecified'

interface Props {
  customerId: string
  customerName?: string | null | undefined
  licenses: CustomerDetailLicenseItem[]
  canCreateOpportunity: boolean
  canEditCustomer: boolean
  today?: Date | undefined
}

interface LicenseRow {
  id: string
  license: CustomerDetailLicenseItem
}

const props = withDefaults(defineProps<Props>(), { customerName: null, today: () => new Date() })
const emit = defineEmits<{
  renew: [license: CustomerDetailLicenseItem]
  'edit-customer': []
}>()

const columns: PaperColumn[] = [
  { key: 'product', label: '产品', width: 'minmax(0, 1.1fr)' },
  { key: 'type', label: '类型', width: 'minmax(0, 0.6fr)' },
  { key: 'status', label: '状态', width: 'minmax(0, 0.7fr)' },
  { key: 'expiry', label: '到期', width: 'minmax(0, 1.25fr)' },
  { key: 'users', label: '人数 · 签发', width: 'minmax(0, 1.15fr)' },
  { key: 'renewal', label: '续费商机', width: 'minmax(0, 0.8fr)' },
  { key: 'acts', label: '操作', width: '86px' },
]

const keyOf = (license: CustomerDetailLicenseItem): string => license.product_public_id ?? UNSPECIFIED_KEY
const rows = computed<LicenseRow[]>(() => (props.licenses ?? []).map(license => ({ id: keyOf(license), license })))

// ---- 申请记录：第一次展开时读一次，之后缓存 ----
const openKey = ref<string | null>(null)
const records = ref<LicenseApplicationResponse[] | null>(null)
const recordsLoading = ref(false)
const recordsError = ref<FeedbackError | null>(null)

const openRecords = computed<LicenseApplicationResponse[]>(() =>
  openKey.value === null || records.value === null
    ? []
    : records.value.filter(application => (application.product_public_id ?? UNSPECIFIED_KEY) === openKey.value))

const openProduct = computed<CustomerDetailLicenseItem | undefined>(() =>
  openKey.value === null ? undefined : rows.value.find(row => row.id === openKey.value)?.license)

const loadRecords = async (): Promise<void> => {
  if (records.value !== null || recordsLoading.value) return
  recordsLoading.value = true
  recordsError.value = null
  try {
    records.value = await licenseApplicationApi.list(props.customerId)
  } catch (error) {
    recordsError.value = toFeedbackError(error, '申请记录')
  } finally {
    recordsLoading.value = false
  }
}

const toggleRow = async (row: LicenseRow): Promise<void> => {
  openKey.value = openKey.value === row.id ? null : row.id
  if (openKey.value !== null) await loadRecords()
}

// ---- 单元格 ----
const isLicensed = (license: CustomerDetailLicenseItem): boolean => license.license_type != null
const isUnspecified = (license: CustomerDetailLicenseItem): boolean => (license.product_public_id ?? '') === '' && isLicensed(license)

const typeText = (license: CustomerDetailLicenseItem): string => {
  if (!isLicensed(license)) return '-'
  return license.license_type === 'TRIAL' ? LICENSE_STATUS_LABELS.trial : LICENSE_STATUS_LABELS.official
}

const STATUS_TEXT: Record<string, string> = { none: '未授权', expired: '已过期', trial: '试用中', official: '有效', permanent: '永久' }
const statusOf = (license: CustomerDetailLicenseItem): { label: string; tone: string } => {
  const status = licenseCardStatus(license, props.today)
  return { label: STATUS_TEXT[status] ?? status, tone: status === 'expired' ? 'danger' : 'neutral' }
}
const countdownOf = (license: CustomerDetailLicenseItem): string =>
  isLicensed(license) ? licenseCountdownText(license, 'card', props.today) : '签约后申请'
const expiryNoteOf = (license: CustomerDetailLicenseItem): string => (isLicensed(license) ? licenseExpiryNote(license) : '')
const attentionTone = (license: CustomerDetailLicenseItem): string => licenseAttention(license, props.today)
const usersText = (license: CustomerDetailLicenseItem): string => {
  const users = license.authorized_users
  return users == null ? '-' : `${users} 人`
}
const issuedText = (license: CustomerDetailLicenseItem): string =>
  (license.issued_on ?? '') === '' ? '' : `${license.issued_on} 签发`

// 永久授权不需要续费；有在途续费商机时只显示阶段，不给按钮。
const renewable = (license: CustomerDetailLicenseItem): boolean =>
  isLicensed(license) && license.is_permanent !== true && !isPermanentLicense(license)
const renewalText = (license: CustomerDetailLicenseItem): string => {
  if (!isLicensed(license)) return '-'
  const stage = license.renewal_opportunity?.stage_name?.trim() ?? ''
  if (stage !== '') return stage
  if (!renewable(license) || license.product_is_active !== true || !props.canCreateOpportunity) return '—'
  return '未发起'
}
const showRenewButton = (license: CustomerDetailLicenseItem): boolean =>
  renewable(license)
  && !isUnspecified(license)
  && license.renewal_opportunity == null
  && license.product_is_active === true
  && props.canCreateOpportunity
const showEditCustomerButton = (license: CustomerDetailLicenseItem): boolean => isUnspecified(license) && props.canEditCustomer
const initialOf = (license: CustomerDetailLicenseItem): string => (license.product_name ?? '').trim().charAt(0) || '?'
</script>

<template>
  <PaperList
    :columns="columns"
    :items="rows"
    interactive
    :expanded-id="openKey"
    @row-click="toggleRow"
    :row-aria-label="row => `${licenseProductName(row.license)}，${statusOf(row.license).label}，点击查看申请记录`"
    empty-text="还没有产品和授权"
    data-testid="customer-licenses-paper"
  >
    <template #row="{ item }">
      <span class="plist__who">
        <span class="plist__ava" aria-hidden="true">{{ initialOf(item.license) }}</span>
        <span class="plist__name">{{ licenseProductName(item.license) }}</span>
      </span>
      <span class="plist__text">{{ typeText(item.license) }}</span>
      <span class="plist__status" :data-tone="statusOf(item.license).tone">{{ statusOf(item.license).label }}</span>
      <span class="plist__stack">
        <span class="plist__text" :data-tone="attentionTone(item.license)">{{ countdownOf(item.license) }}</span>
        <span v-if="expiryNoteOf(item.license)" class="plist__sub">{{ expiryNoteOf(item.license) }}</span>
      </span>
      <span class="plist__stack">
        <span class="plist__text tabular-nums">{{ usersText(item.license) }}</span>
        <span v-if="issuedText(item.license)" class="plist__sub">{{ issuedText(item.license) }}</span>
      </span>
      <span class="plist__text">{{ renewalText(item.license) }}</span>
      <span v-if="showRenewButton(item.license) || showEditCustomerButton(item.license)" class="plist__acts">
        <Button
          v-if="showRenewButton(item.license)"
          variant="ghost"
          size="icon-sm"
          :aria-label="`为 ${licenseProductName(item.license)} 发起续费`"
          @click.stop="emit('renew', item.license)"
        >
          <RefreshCw class="w-4 h-4" aria-hidden="true" />
        </Button>
        <Button
          v-if="showEditCustomerButton(item.license)"
          variant="ghost"
          size="icon-sm"
          aria-label="手工登记的授权，去编辑客户"
          @click.stop="emit('edit-customer')"
        >
          <Pencil class="w-4 h-4" aria-hidden="true" />
        </Button>
      </span>
      <span v-else class="plist__acts">
        <ChevronDown class="plist__chev w-4 h-4 text-muted-foreground" aria-hidden="true" />
      </span>
    </template>

    <template #row-expand="{ item }">
      <CustomerLicenseRecords
        embedded
        :product-name="openProduct ? licenseProductName(openProduct) : ''"
        :customer-name="props.customerName"
        :records="openRecords"
        :loading="recordsLoading"
        :error="recordsError"
        :test-key="item.id"
        @close="openKey = null"
        @retry="records = null; loadRecords()"
      />
    </template>
  </PaperList>
</template>
