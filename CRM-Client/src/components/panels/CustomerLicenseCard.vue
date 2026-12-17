<script setup lang="ts">
/**
 * 一张授权卡：一个产品一条当前授权。
 * 倒计时、到期日、签发日、有效期、授权人数、有效期条、续费商机状态、申请记录。
 * 只有需要关注的卡才换浅底和描边（已过期或 7 天内到期用红，30 天内到期用琥珀）。
 */
import { computed } from 'vue'
import { ChevronDown, RefreshCw } from 'lucide-vue-next'
import { StatusBadge } from '@/components/crmwolf'
import { Button } from '@/components/ui/button'
import {
  licenseAttention,
  licenseCardStatus,
  licenseCountdownText,
  licenseExpiryNote,
  licenseMetaText,
  licenseProductName,
  licenseTermPercent,
  licenseValidityText,
  type CustomerDetailLicenseItem
} from '@/utils/licenseStatus'

type CardLayout = 'wide' | 'half' | 'third' | 'stack'

interface Props {
  license: CustomerDetailLicenseItem
  layout: CardLayout
  recordsOpen: boolean
  canRenew: boolean
  canEditCustomer: boolean
  today?: Date | undefined
}

const props = defineProps<Props>()
const emit = defineEmits<{
  'toggle-records': []
  'renew': []
  'edit-customer': []
}>()

const licensed = computed<boolean>(() => props.license.license_type != null)
const unspecified = computed<boolean>(() => (props.license.product_public_id ?? '') === '' && licensed.value)
const attention = computed<string>(() => licenseAttention(props.license, props.today))
const isWide = computed<boolean>(() => props.layout === 'wide')
const initial = computed<string>(() => (props.license.product_name ?? '').trim().charAt(0) || '?')

const countdown = computed<string>(() => licenseCountdownText(props.license, 'card', props.today))
const expiryNote = computed<string>(() => (licensed.value ? licenseExpiryNote(props.license) : ''))
const meta = computed<string>(() => {
  if (!licensed.value) return '从商机签约后申请 License，签发后显示在这里'
  if (unspecified.value) return '手工登记的授权，没有填产品'
  return licenseMetaText(props.license)
})
const termPercent = computed<number | null>(() => licenseTermPercent(props.license, props.today))

// 永久授权不需要续费：按设计稿显示「—」，不给「发起续费」。
const renewable = computed<boolean>(() => licensed.value && props.license.is_permanent !== true)

const renewal = computed<{ text: string; tone: 'warning' | 'neutral' } | null>(() => {
  if (!licensed.value) return null
  const stage = props.license.renewal_opportunity?.stage_name?.trim() ?? ''
  if (stage !== '') return { text: stage, tone: 'neutral' }
  if (!renewable.value || props.license.product_is_active !== true || !props.canRenew) return { text: '—', tone: 'neutral' }
  return { text: '未发起', tone: attention.value === 'neutral' ? 'neutral' : 'warning' }
})

const hasRenewalOpportunity = computed<boolean>(() => props.license.renewal_opportunity != null)

// 有在途续费商机时只显示商机阶段，不给按钮。
const showRenewButton = computed<boolean>(() =>
  renewable.value
  && !unspecified.value
  && !hasRenewalOpportunity.value
  && props.license.product_is_active === true
  && props.canRenew
)
const validity = computed<string>(() => licenseValidityText(props.license))
const usersText = computed<string>(() => {
  const users = props.license.authorized_users
  return users == null ? '—' : `${users} 人`
})
const issuedText = computed<string>(() => props.license.issued_on ?? '—')
</script>

<template>
  <article
    class="customer-license-card"
    :class="[`is-${layout}`, { 'has-attention': attention !== 'neutral' }]"
    :data-tone="attention"
    :data-testid="`customer-license-card-${license.product_public_id ?? 'unspecified'}`"
  >
    <header class="customer-license-card__head">
      <span class="mono-chip" aria-hidden="true">{{ initial }}</span>
      <h4 class="customer-license-card__name">{{ licenseProductName(license) }}</h4>
      <StatusBadge type="licenseStatus" :status="licenseCardStatus(license, today)" />
    </header>

    <template v-if="licensed">
      <div class="customer-license-card__hero-row">
        <span class="customer-license-card__hero" :data-tone="attention">{{ countdown }}</span>
        <span v-if="expiryNote !== ''" class="customer-license-card__note">{{ expiryNote }}</span>
      </div>

      <dl v-if="isWide" class="customer-license-card__cols">
        <div>
          <dt>授权人数</dt>
          <dd>{{ usersText }}</dd>
        </div>
        <div>
          <dt>签发日期</dt>
          <dd>{{ issuedText }}</dd>
        </div>
        <div>
          <dt>有效期</dt>
          <dd>{{ validity !== '' ? validity : '—' }}</dd>
        </div>
        <div>
          <dt>续费商机</dt>
          <dd>{{ renewal?.text ?? '—' }}</dd>
        </div>
      </dl>
      <p v-else-if="!isWide" class="customer-license-card__meta">{{ meta }}</p>

      <div v-if="termPercent !== null" class="term" :aria-label="`有效期剩余 ${termPercent}%`">
        <span class="term-fill" :class="`is-${attention}`" :style="{ width: `${termPercent}%` }"></span>
      </div>
      <div v-else-if="license.is_permanent" class="term" aria-label="永久有效">
        <span class="term-fill is-permanent"></span>
      </div>
    </template>
    <template v-else>
      <p class="customer-license-card__hero is-none">还没有授权</p>
      <p class="customer-license-card__meta">{{ meta }}</p>
    </template>

    <footer class="customer-license-card__foot">
      <span v-if="licensed && !isWide && !unspecified" class="kv">
        续费商机<b :data-tone="renewal?.tone">{{ renewal?.text ?? '—' }}</b>
      </span>
      <span v-else-if="!licensed" class="kv is-muted">在业务旅程里申请</span>
      <span v-else class="kv is-muted"></span>
      <span class="customer-license-card__actions">
        <Button
          v-if="(license.application_count ?? 0) > 0"
          variant="ghost"
          size="sm"
          class="customer-license-card__ghost"
          :aria-expanded="recordsOpen"
          :data-testid="`customer-license-records-toggle-${license.product_public_id ?? 'unspecified'}`"
          @click="emit('toggle-records')"
        >
          申请记录 {{ license.application_count ?? 0 }}
          <ChevronDown class="h-4 w-4 transition-transform" :class="{ 'rotate-180': recordsOpen }" aria-hidden="true" />
        </Button>
        <Button
          v-if="showRenewButton"
          variant="outline"
          size="sm"
          :data-testid="`customer-license-renew-${license.product_public_id}`"
          @click="emit('renew')"
        >
          <RefreshCw class="h-4 w-4" aria-hidden="true" />
          发起续费
        </Button>
        <Button
          v-else-if="unspecified && canEditCustomer"
          variant="ghost"
          size="sm"
          class="customer-license-card__ghost"
          data-testid="customer-license-specify-product"
          @click="emit('edit-customer')"
        >
          编辑客户里补选产品
        </Button>
      </span>
    </footer>
  </article>
</template>

<style scoped lang="scss">
.customer-license-card {
  position: relative;
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 16px;
  border-radius: var(--radius-lg);
  border: 1px solid hsl(var(--hairline));
  background: hsl(var(--card));
  box-shadow: var(--shadow-1);

  &.has-attention[data-tone='warning'] {
    border-color: hsl(var(--status-warning) / var(--status-border-mix));
    background: linear-gradient(0deg, hsl(var(--status-warning) / 0.07), hsl(var(--status-warning) / 0.07)), hsl(var(--card));
  }

  &.has-attention[data-tone='danger'] {
    border-color: hsl(var(--status-danger) / var(--status-border-mix));
    background: linear-gradient(0deg, hsl(var(--status-danger) / 0.06), hsl(var(--status-danger) / 0.06)), hsl(var(--card));
  }
}

.customer-license-card__head {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.mono-chip {
  width: 24px;
  height: 24px;
  flex: none;
  border-radius: var(--radius-sm);
  background: hsl(var(--wash-selected));
  color: hsl(var(--foreground));
  font-size: var(--font-size-caption);
  line-height: 24px;
  font-weight: 600;
  text-align: center;
  user-select: none;
}

.customer-license-card__name {
  margin: 0;
  min-width: 0;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--font-size-body);
  font-weight: 600;
  color: hsl(var(--foreground));
}

.customer-license-card__hero-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  margin-top: 12px;
}

.customer-license-card__hero {
  font-size: var(--font-size-control-sm);
  line-height: 20px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  color: hsl(var(--foreground));

  &[data-tone='danger'] {
    color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
  }

  &[data-tone='warning'] {
    color: color-mix(in srgb, hsl(var(--status-warning)) var(--status-fg-mix), hsl(var(--foreground)));
  }

  &.is-none {
    font-weight: 500;
    color: hsl(var(--muted-foreground));
  }
}

.customer-license-card__note {
  flex: none;
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));
  font-variant-numeric: tabular-nums;
}

.customer-license-card__meta {
  margin: 6px 0 0;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
  color: hsl(var(--muted-foreground));
  font-variant-numeric: tabular-nums;
}

.customer-license-card__cols {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 16px;
  margin: 12px 0 0;

  dt {
    margin: 0;
    font-size: var(--font-size-caption);
    color: hsl(var(--muted-foreground));
  }

  dd {
    margin: 2px 0 0;
    font-size: var(--font-size-body);
    font-weight: 500;
    color: hsl(var(--foreground));
    font-variant-numeric: tabular-nums;
  }
}

.term {
  margin-top: 12px;
  height: 6px;
  border-radius: 9999px;
  background: hsl(var(--foreground) / 0.08);
  overflow: hidden;
}

.term-fill {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: hsl(var(--foreground) / 0.34);

  &.is-danger {
    background: hsl(var(--status-danger));
  }

  &.is-warning {
    background: hsl(var(--status-warning));
  }

  &.is-permanent {
    width: 100% !important;
    background: linear-gradient(90deg, hsl(var(--foreground) / 0.34) 0%, hsl(var(--foreground) / 0.34) 72%, hsl(var(--foreground) / 0) 100%);
  }
}

.customer-license-card__foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 12px;
  min-width: 0;
}

.kv {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));

  b {
    margin-left: 6px;
    font-weight: 600;
    color: hsl(var(--foreground));

    &[data-tone='warning'] {
      color: color-mix(in srgb, hsl(var(--status-warning)) var(--status-fg-mix), hsl(var(--foreground)));
    }
  }

  &.is-muted {
    color: hsl(var(--muted-foreground));
  }
}

.customer-license-card__actions {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
  flex: none;
}

.customer-license-card__ghost {
  color: hsl(var(--muted-foreground));

  &:hover {
    color: hsl(var(--foreground));
  }
}

@media (max-width: 767px) {
  .customer-license-card__cols {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
