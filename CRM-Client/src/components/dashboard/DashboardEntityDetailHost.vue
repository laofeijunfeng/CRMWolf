<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import LeadDetailSheet from '@/components/panels/LeadDetailSheet.vue'
import CustomerDetailSheet from '@/components/panels/CustomerDetailSheet.vue'
import DealJourneyDetailSheet from '@/components/panels/DealJourneyDetailSheet.vue'
import OpportunityDetailSheet from '@/components/panels/OpportunityDetailSheet.vue'
import ContractDetailSheet from '@/components/panels/ContractDetailSheet.vue'
import PaymentPlanDetailSheet from '@/components/panels/PaymentPlanDetailSheet.vue'
import PaymentRecordDetailSheet from '@/components/panels/PaymentRecordDetailSheet.vue'
import InvoiceDetailSheet from '@/components/panels/InvoiceDetailSheet.vue'
import type { DashboardDrilldownRow } from '@/schemas/dashboard'

interface Props {
  row: DashboardDrilldownRow | null
}

const props = defineProps<Props>()

const emit = defineEmits<{
  close: []
  refresh: []
}>()

// Secondary customer jump (e.g., clicking customer link inside DealJourney or PaymentPlan)
const overrideCustomerId = ref<string | null>(null)

watch(
  () => props.row,
  () => {
    overrideCustomerId.value = null
  },
)

function toNumericId(raw: string | null | undefined): number | null {
  if (raw === null || raw === undefined || raw === '') return null
  const num = Number(raw)
  return Number.isFinite(num) ? num : null
}

const activeType = computed(() => {
  if (overrideCustomerId.value !== null) return 'customer_override'
  return props.row?.entity_type ?? null
})

const customerTargetId = computed<string | null>(() => {
  if (overrideCustomerId.value !== null) return overrideCustomerId.value
  if (props.row === null) return null
  if (props.row.entity_type === 'customer') return props.row.entity_id
  if (props.row.entity_type === 'customer_activity') return props.row.customer_id ?? null
  return null
})

const customerTargetPanel = computed<'customer-info' | 'followup' | null>(() => {
  if (overrideCustomerId.value !== null) return null
  if (props.row?.entity_type === 'customer_activity') return 'followup'
  return null
})

function handleVisibleChange(nextVisible: boolean): void {
  if (!nextVisible) {
    if (overrideCustomerId.value !== null) {
      overrideCustomerId.value = null
      return
    }
    emit('close')
  }
}

function handleViewCustomer(customerId: string): void {
  if (customerId !== '') {
    overrideCustomerId.value = customerId
  }
}
</script>

<template>
  <!-- 线索 -->
  <LeadDetailSheet
    v-if="activeType === 'lead' && row !== null"
    :lead-id="row.entity_id"
    :visible="true"
    elevated
    @update:visible="handleVisibleChange"
    @refresh="emit('refresh')"
  />

  <!-- 客户 / 客户活动（打开对应客户动态时间线）/ 二级跳转客户 -->
  <CustomerDetailSheet
    v-else-if="(activeType === 'customer' || activeType === 'customer_activity' || activeType === 'customer_override') && customerTargetId !== null"
    :customer-id="customerTargetId"
    :target-panel="customerTargetPanel"
    :visible="true"
    elevated
    @update:visible="handleVisibleChange"
    @view-customer="handleViewCustomer"
    @refresh="emit('refresh')"
  />

  <!-- 业务旅程 -->
  <DealJourneyDetailSheet
    v-else-if="activeType === 'business_journey' && row !== null"
    :customer-id="row.customer_id ?? null"
    :customer-name="row.subtitle ?? ''"
    :journey-id="row.entity_id"
    :journey-name="row.title"
    :visible="true"
    elevated
    @update:visible="handleVisibleChange"
    @view-customer="handleViewCustomer"
    @refresh="emit('refresh')"
  />

  <!-- 商机 -->
  <OpportunityDetailSheet
    v-else-if="activeType === 'opportunity' && row !== null"
    :opportunity-id="row.entity_id"
    :visible="true"
    elevated
    @update:visible="handleVisibleChange"
    @refresh="emit('refresh')"
  />

  <!-- 合同 -->
  <ContractDetailSheet
    v-else-if="activeType === 'contract' && row !== null"
    :contract-id="toNumericId(row.entity_id)"
    :visible="true"
    elevated
    @update:visible="handleVisibleChange"
    @refresh="emit('refresh')"
  />

  <!-- 回款计划 -->
  <PaymentPlanDetailSheet
    v-else-if="activeType === 'payment_plan' && row !== null"
    :plan-id="toNumericId(row.entity_id)"
    :visible="true"
    elevated
    @update:visible="handleVisibleChange"
    @view-customer="(cid) => handleViewCustomer(cid)"
    @refresh="emit('refresh')"
  />

  <!-- 回款记录 -->
  <PaymentRecordDetailSheet
    v-else-if="activeType === 'payment' && row !== null"
    :record-id="toNumericId(row.entity_id)"
    :visible="true"
    elevated
    @update:visible="handleVisibleChange"
    @refresh="emit('refresh')"
  />

  <!-- 发票 -->
  <InvoiceDetailSheet
    v-else-if="activeType === 'invoice' && row !== null"
    :invoice-id="toNumericId(row.entity_id)"
    :visible="true"
    elevated
    @update:visible="handleVisibleChange"
    @refresh="emit('refresh')"
  />
</template>
