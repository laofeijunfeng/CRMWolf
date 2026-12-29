<script setup lang="ts">
/**
 * 客户详情「授权」卡的正文：一个产品一张授权卡，按紧急度排好（后端已排）。
 * - 1 张通栏、2 张各半、3 张各三分之一；更多按 3 张一行，最后一行只剩 1 张时通栏。
 * - 超过 3 张默认只展开最紧急的 3 张，其余折成一行；「显示全部」后可「收起」。
 * - 「申请记录 N」在卡片下方通栏展开该产品的 License 申请，同一时间只展开一个产品。
 */
import { computed, ref } from 'vue'
import { ChevronDown } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import licenseApplicationApi, { type LicenseApplicationResponse } from '@/api/licenseApplication'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import {
  licenseAttention,
  licenseExpiryNote,
  licenseProductName,
  type CustomerDetailLicenseItem
} from '@/utils/licenseStatus'
import CustomerLicenseCard from './CustomerLicenseCard.vue'
import CustomerLicenseRecords from './CustomerLicenseRecords.vue'

const COLLAPSE_LIMIT = 3
const UNSPECIFIED_KEY = 'unspecified'

interface Props {
  customerId: string
  customerName?: string | null | undefined
  licenses: CustomerDetailLicenseItem[]
  canCreateOpportunity: boolean
  canEditCustomer: boolean
  mobile?: boolean
  today?: Date | undefined
}

interface CardRow {
  cards: CustomerDetailLicenseItem[]
  wide: boolean
}

const props = withDefaults(defineProps<Props>(), { customerName: null, mobile: false, today: () => new Date() })
const emit = defineEmits<{
  'renew': [license: CustomerDetailLicenseItem]
  'edit-customer': []
}>()

const expandedAll = ref(false)
const openKey = ref<string | null>(null)
const records = ref<LicenseApplicationResponse[] | null>(null)
const recordsLoading = ref(false)
const recordsError = ref<FeedbackError | null>(null)

const items = computed<CustomerDetailLicenseItem[]>(() => props.licenses ?? [])
const total = computed<number>(() => items.value.length)
const visible = computed<CustomerDetailLicenseItem[]>(() =>
  expandedAll.value ? items.value : items.value.slice(0, COLLAPSE_LIMIT)
)
const rest = computed<CustomerDetailLicenseItem[]>(() => (expandedAll.value ? [] : items.value.slice(COLLAPSE_LIMIT)))

const keyOf = (license: CustomerDetailLicenseItem): string => license.product_public_id ?? UNSPECIFIED_KEY

const rows = computed<CardRow[]>(() => {
  if (props.mobile) return visible.value.map((license) => ({ cards: [license], wide: false }))
  if (visible.value.length <= 2) return visible.value.length === 0 ? [] : [{ cards: visible.value, wide: visible.value.length === 1 }]
  const result: CardRow[] = []
  for (let index = 0; index < visible.value.length; index += 3) {
    const chunk = visible.value.slice(index, index + 3)
    result.push({ cards: chunk, wide: chunk.length === 1 })
  }
  return result
})

const layoutOf = (row: CardRow): 'wide' | 'half' | 'third' | 'stack' => {
  if (props.mobile) return 'stack'
  if (row.wide) return 'wide'
  return row.cards.length === 2 ? 'half' : 'third'
}

const isLicensed = (license: CustomerDetailLicenseItem): boolean => license.license_type != null
const needsAttention = (license: CustomerDetailLicenseItem): boolean => isLicensed(license) && licenseAttention(license, props.today) !== 'neutral'

const restText = computed<string>(() => {
  const hidden = rest.value
  const count = hidden.length
  if (count === 0) return ''
  if (hidden.every((license) => !isLicensed(license))) return `其余 ${count} 个还没有授权`
  const dated = hidden.find((license) => isLicensed(license) && license.is_permanent !== true && (license.expiry_date ?? '') !== '')
  if (dated === undefined) return `其余 ${count} 个均为永久`
  const earliest = licenseExpiryNote(dated)
  const attentionCount = hidden.filter(needsAttention).length
  if (attentionCount > 0) return `其余 ${count} 个中 ${attentionCount} 个需要关注 · 最早 ${earliest}`
  return `其余 ${count} 个授权正常 · 最早 ${earliest}`
})

const openRecords = computed<LicenseApplicationResponse[]>(() => {
  if (openKey.value === null || records.value === null) return []
  return records.value.filter((application) => (application.product_public_id ?? UNSPECIFIED_KEY) === openKey.value)
})
const openProduct = computed<CustomerDetailLicenseItem | undefined>(() =>
  openKey.value === null ? undefined : items.value.find((license) => keyOf(license) === openKey.value)
)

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

const toggleRecords = async (license: CustomerDetailLicenseItem): Promise<void> => {
  const key = keyOf(license)
  if (openKey.value === key) {
    openKey.value = null
    return
  }
  openKey.value = key
  await loadRecords()
}

const closeRecords = (): void => {
  openKey.value = null
}

const recordCountLabel = computed<string>(() => {
  const product = openProduct.value
  return product === undefined ? '' : licenseProductName(product)
})

const toneClass = (license: CustomerDetailLicenseItem | undefined): string => {
  if (license === undefined) return ''
  const tone = licenseAttention(license, props.today)
  return tone === 'neutral' ? '' : `is-${tone}`
}

const collapse = (): void => {
  expandedAll.value = false
}

defineExpose({
  /** 切换客户时收回到默认状态。 */
  reset: (): void => {
    expandedAll.value = false
    openKey.value = null
    records.value = null
    recordsError.value = null
  },
  expanded: computed(() => expandedAll.value),
  collapse
})
</script>

<template>
  <div class="customer-licenses-board">
    <p v-if="total === 0" class="m-0 text-caption text-muted-foreground">还没有产品和授权</p>

    <template v-for="(row, rowIndex) in rows" :key="rowIndex">
      <div class="customer-licenses-board__tray" :class="`is-${layoutOf(row)}`">
        <CustomerLicenseCard
          v-for="license in row.cards"
          :key="keyOf(license)"
          :license="license"
          :layout="layoutOf(row)"
          :records-open="openKey === keyOf(license)"
          :can-renew="canCreateOpportunity"
          :can-edit-customer="canEditCustomer"
          :today="today"
          @toggle-records="toggleRecords(license)"
          @renew="emit('renew', license)"
          @edit-customer="emit('edit-customer')"
        />
      </div>

      <CustomerLicenseRecords
        v-if="openKey !== null"
        :product-name="recordCountLabel"
        :customer-name="props.customerName"
        :records="openRecords"
        :loading="recordsLoading"
        :error="recordsError"
        :test-key="openKey"
        @close="closeRecords"
        @retry="records = null; loadRecords()"
      />
    </template>

    <div v-if="rest.length > 0" class="customer-licenses-board__rest" data-testid="customer-licenses-rest">
      <span class="min-w-0 truncate text-caption text-muted-foreground tabular-nums" :class="toneClass(rest[0])">{{ restText }}</span>
      <Button variant="ghost" size="sm" class="shrink-0" data-testid="customer-licenses-expand" @click="expandedAll = true">
        显示全部 {{ total }} 个
        <ChevronDown class="h-4 w-4" aria-hidden="true" />
      </Button>
    </div>
  </div>
</template>

<style scoped lang="scss">
.customer-licenses-board {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.count-chip {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 18px;
  height: 18px;
  margin-left: 6px;
  padding: 0 5px;
  border-radius: 9999px;
  background: hsl(var(--muted));
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  font-weight: 600;
  line-height: 1;
  font-variant-numeric: tabular-nums;
  vertical-align: middle;
}

.customer-licenses-board__tray {
  display: grid;
  gap: 12px;
  min-width: 0;

  &.is-wide,
  &.is-stack {
    grid-template-columns: minmax(0, 1fr);
  }

  &.is-half {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  &.is-third {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }

  @media (max-width: 1023px) {
    &.is-third {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
  }

  @media (max-width: 767px) {
    &.is-half,
    &.is-third {
      grid-template-columns: minmax(0, 1fr);
    }
  }
}

.customer-licenses-board__rest {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-width: 0;
}
</style>
