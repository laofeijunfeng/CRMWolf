<script setup lang="ts">
/**
 * GlobalSearchDetailHost.vue
 *
 * Mounts in-place right-side DetailSheet overlays opened from GlobalSearchModal
 * directly inside AppLayout without navigating away from the current page.
 */
import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useGlobalSearchStore } from '@/stores/globalSearch'
import CustomerDetailSheet from '@/components/panels/CustomerDetailSheet.vue'
import OpportunityDetailSheet from '@/components/panels/OpportunityDetailSheet.vue'
import ContractDetailSheet from '@/components/panels/ContractDetailSheet.vue'
import InvoiceDetailSheet from '@/components/panels/InvoiceDetailSheet.vue'
import DealJourneyDetailSheet from '@/components/panels/DealJourneyDetailSheet.vue'

const globalSearchStore = useGlobalSearchStore()
const { activeSheet } = storeToRefs(globalSearchStore)

const customerVisible = computed({
  get: () => activeSheet.value?.type === 'customer',
  set: (value: boolean) => {
    if (!value) globalSearchStore.closeActiveSheet()
  },
})

const opportunityVisible = computed({
  get: () => activeSheet.value?.type === 'opportunity',
  set: (value: boolean) => {
    if (!value) globalSearchStore.closeActiveSheet()
  },
})

const contractVisible = computed({
  get: () => activeSheet.value?.type === 'contract',
  set: (value: boolean) => {
    if (!value) globalSearchStore.closeActiveSheet()
  },
})

const invoiceVisible = computed({
  get: () => activeSheet.value?.type === 'invoice',
  set: (value: boolean) => {
    if (!value) globalSearchStore.closeActiveSheet()
  },
})

const journeyVisible = computed({
  get: () => activeSheet.value?.type === 'deal_journey',
  set: (value: boolean) => {
    if (!value) globalSearchStore.closeActiveSheet()
  },
})

function handleViewCustomer(customerId: string): void {
  globalSearchStore.openCustomerSheet(customerId)
}
</script>

<template>
  <CustomerDetailSheet
    v-if="activeSheet?.type === 'customer'"
    :visible="customerVisible"
    :customer-id="activeSheet.customerId"
    :target-panel="activeSheet.targetPanel ?? null"
    :target-activity-id="activeSheet.targetActivityId ?? null"
    :target-discussion-id="activeSheet.targetDiscussionId ?? null"
    @update:visible="customerVisible = $event"
    @view-customer="handleViewCustomer"
  />

  <OpportunityDetailSheet
    v-else-if="activeSheet?.type === 'opportunity'"
    :visible="opportunityVisible"
    :opportunity-id="activeSheet.opportunityId"
    :target-discussion-id="activeSheet.targetDiscussionId ?? null"
    @update:visible="opportunityVisible = $event"
  />

  <ContractDetailSheet
    v-else-if="activeSheet?.type === 'contract'"
    :visible="contractVisible"
    :contract-id="activeSheet.contractId"
    :target-discussion-id="activeSheet.targetDiscussionId ?? null"
    @update:visible="contractVisible = $event"
  />

  <InvoiceDetailSheet
    v-else-if="activeSheet?.type === 'invoice'"
    :visible="invoiceVisible"
    :invoice-id="activeSheet.invoiceId"
    @update:visible="invoiceVisible = $event"
  />

  <DealJourneyDetailSheet
    v-else-if="activeSheet?.type === 'deal_journey'"
    :visible="journeyVisible"
    :customer-id="activeSheet.customerId"
    :journey-id="activeSheet.journeyId"
    :journey-name="activeSheet.journeyName ?? ''"
    :target-discussion-id="activeSheet.targetDiscussionId ?? null"
    @update:visible="journeyVisible = $event"
    @view-customer="handleViewCustomer"
  />
</template>
