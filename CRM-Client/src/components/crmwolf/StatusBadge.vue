/**
 * StatusBadge — shared workflow and attribute status presentation.
 *
 * Status text remains the primary cue. The dot and semantic tone provide
 * scanning support without making color the only indicator.
 */
<script setup lang="ts">
import { computed } from 'vue'
import { Badge } from '@/components/ui/badge'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import {
  getStatusPresentation,
  type StatusDomain,
  type StatusTone,
} from '@/utils/statusPresentation'

export type LeadStatus = 'new' | 'following' | 'converted' | 'invalid'
export type CustomerStatus = 'following' | 'won' | 'lost' | 'expired'
export type CustomerDerivedStatusKey = 'not_started' | 'following' | 'repurchasing' | 'won' | 'lost' | 'public_pool'
export type OpportunityStatus = 'active' | 'won' | 'lost'
export type ContractStatus = 'draft' | 'pending_review' | 'signed' | 'expired' | 'terminated'
export type InvoiceStatus = 'draft' | 'pending_review' | 'approved' | 'rejected' | 'issued' | 'cancelled'
export type PaymentPlanStatus = 'pending' | 'partial' | 'completed' | 'overdue'
export type PaymentRecordStatus = 'pending' | 'confirmed' | 'rejected'
export type GenericStatus = 'active' | 'inactive' | 'pending' | 'success' | 'warning' | 'danger'
export type SourceType = string
export type AuthorizationModeType = 'SUBSCRIPTION' | 'PERPETUAL'
export type ProcurementTypeType = 'NEW' | 'RENEWAL' | 'EXPANSION'
export type IndustryType = string
export type CompanyScaleType = '1-50人' | '51-200人' | '201-500人' | '501-1000人' | '1000人以上'

export type StatusType = StatusDomain
defineOptions({ inheritAttrs: false })


const props = defineProps<{
  status: string
  type?: StatusType
  size?: 'default' | 'small'
  /** 覆盖展示文案；语气仍取自映射。用于文案由服务端下发的状态。 */
  label?: string | undefined
}>()

const domain = computed<StatusDomain>(() => props.type ?? 'generic')
const presentation = computed(() => getStatusPresentation(domain.value, props.status))
const statusLabel = computed(() => props.label ?? presentation.value.label)
const size = computed(() => props.size ?? 'default')
const isUnknown = computed(() => presentation.value.traceValue !== undefined)
const statusClasses = computed(() => [
  'status-badge',
  size.value === 'small' ? 'status-badge--small' : '',
])
const statusTone = computed<StatusTone>(() => presentation.value.tone)
const statusTitle = computed(() => {
  if (!isUnknown.value) return undefined
  return `${domain.value}: ${presentation.value.traceValue}`
})
</script>

<template>
  <Tooltip v-if="statusTitle">
    <TooltipTrigger as-child>
      <Badge
        v-bind="$attrs"
        variant="status"
        :class="statusClasses"
        :data-tone="statusTone"
        :data-status-domain="domain"
        :data-status-value="status"
        role="status"
        :aria-label="statusLabel"
      >
        <span class="status-badge-dot" aria-hidden="true"></span>
        {{ statusLabel }}
      </Badge>
    </TooltipTrigger>
    <TooltipContent>{{ statusTitle }}</TooltipContent>
  </Tooltip>
  <Badge
    v-else
    v-bind="$attrs"
    variant="status"
    :class="statusClasses"
    :data-tone="statusTone"
    :data-status-domain="domain"
    :data-status-value="status"
    role="status"
    :aria-label="statusLabel"
  >
    <span class="status-badge-dot" aria-hidden="true"></span>
    {{ statusLabel }}
  </Badge>
</template>

<style scoped lang="scss">
.status-badge {
  display: inline-flex;
  align-items: center;
  padding: 3px 10px;
  font-size: var(--font-size-caption);
  font-weight: 500;
  border-radius: var(--radius-pill);
  white-space: nowrap;
  border: none;
}

.status-badge-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: hsl(var(--tone-indicator, var(--status-neutral)));
  flex: none;
  margin-right: 6px;
}

.status-badge--small {
  padding: 2px 6px;
  font-size: var(--font-size-caption);
}
</style>
